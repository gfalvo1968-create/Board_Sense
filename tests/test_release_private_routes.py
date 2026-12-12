import ast
import unittest
from pathlib import Path

class PrivateRouteTest(unittest.TestCase):
    def test_no_public_blueprint_mount(self):
        tree = ast.parse(Path("main.py").read_text())
        mounts = [node.args[0].value for node in ast.walk(tree)
                  if isinstance(node, ast.Call)
                  and isinstance(node.func, ast.Attribute)
                  and node.func.attr == "mount"
                  and node.args and isinstance(node.args[0], ast.Constant)]
        self.assertNotIn("/blueprints", mounts)
        self.assertNotIn("/multi-board-crops", mounts)
        self.assertIn("/Static", mounts)

if __name__ == "__main__":
    unittest.main()
