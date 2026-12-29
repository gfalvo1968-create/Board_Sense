"""Synthetic archive fixtures for opt-in manifest loader and staging dispatch."""
import hashlib
import io
import json
import os
import unittest
import zipfile
from unittest.mock import Mock, patch
from PIL import Image
from routes import recovered_library_loader as legacy
from routes import recovered_manifest_loader as manifest


class ManifestDispatchTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(patch.stopall)
        self.env = patch.dict(os.environ, {
            'RAILWAY_ENVIRONMENT_NAME': 'staging',
            'BOARD_SENSE_ENV': 'staging',
            'SPIKE_MANIFEST_LOADER_ENABLED': 'true',
            'SPIKE_LIBRARY_ENDPOINT': 'https://example.invalid',
            'SPIKE_LIBRARY_REGION': 'us-east-1',
            'SPIKE_LIBRARY_ACCESS_KEY_ID': 'fixture',
            'SPIKE_LIBRARY_SECRET_ACCESS_KEY': 'fixture',
            'SPIKE_LIBRARY_BUCKET': 'fixture',
        }).start()
        image = io.BytesIO()
        Image.new('RGB', (24, 24), 'green').save(image, format='PNG')
        self.raw = image.getvalue()
        self.digest = hashlib.sha256(self.raw).hexdigest()
        self.path = 'images/' + self.digest + '.png'
        self.rows = [{'path': self.path, 'sha256': self.digest}]
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, 'w') as z:
            z.writestr(self.path, self.raw)
            z.writestr('library_index.json', json.dumps(self.rows))
        self.archive = archive.getvalue()
        self.sha = hashlib.sha256(self.archive).hexdigest()
        patch.object(legacy, 'ARCHIVE_SHA256', self.sha).start()
        patch.object(manifest, 'IMAGE_COUNT', 1).start()
        patch.object(manifest, 'INVENTORY_SHA256', manifest.inventory_digest(
            [self.path, 'library_index.json'], self.rows)).start()
        self.body = Mock()
        self.body.iter_chunks.return_value = iter([self.archive])
        self.client = patch('boto3.client').start()
        self.client.return_value.get_object.return_value = {
            'ContentLength': len(self.archive), 'Body': self.body}

    def test_enabled_dispatch_preserves_record_contract(self):
        result = legacy.read_staging_bucket((self.digest,))
        self.assertEqual(result, {'verified_count': 1, 'approved_count': 1,
            'records': [{'id': self.digest, 'bytes': self.raw, 'sha256': self.digest,
                         'approved': True, 'authorized': True}]})
        self.body.close.assert_called_once()

    def test_default_dispatch_uses_unchanged_loader(self):
        os.environ.pop('SPIKE_MANIFEST_LOADER_ENABLED')
        with patch.object(legacy, 'read_library', return_value={'legacy': True}) as old:
            self.assertEqual(legacy.read_staging_bucket(()), {'legacy': True})
            old.assert_called_once()
        self.body.close.assert_called_once()

    def test_no_automatic_approvals(self):
        self.assertEqual(legacy.read_staging_bucket(()),
                         {'verified_count': 1, 'approved_count': 0, 'records': []})

    def test_invalid_inventory_fails_without_fallback(self):
        with patch.object(manifest, 'INVENTORY_SHA256', '0' * 64), patch.object(legacy, 'read_library') as old:
            with self.assertRaisesRegex(ValueError, 'Trusted inventory mismatch'):
                legacy.read_staging_bucket((self.digest,))
            old.assert_not_called()
        self.body.close.assert_called_once()

    def test_unknown_approval(self):
        with self.assertRaises(ValueError):
            legacy.read_staging_bucket(('0' * 64,))

    def test_duplicate_approval(self):
        with self.assertRaises(ValueError):
            legacy.read_staging_bucket((self.digest, self.digest))

    def test_production_denied_before_download(self):
        os.environ['BOARD_SENSE_ENV'] = 'production'
        with self.assertRaises(RuntimeError):
            legacy.read_staging_bucket((self.digest,))
        self.client.assert_not_called()

    def test_wrong_archive_hash(self):
        with patch.object(legacy, 'ARCHIVE_SHA256', '0' * 64):
            with self.assertRaisesRegex(ValueError, 'Archive integrity mismatch'):
                legacy.read_staging_bucket((self.digest,))
