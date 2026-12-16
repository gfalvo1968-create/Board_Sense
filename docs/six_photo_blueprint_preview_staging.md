# Six-photo blueprint preview verification — staging only

Date: 2026-12-15 (Eastern). Investigation reproduced using the original Test 130 images in their original order, the deployed detector sources at dd33a5b504b120dbed885ad27fa17c7c2328d7fb and OpenCV 5.0.0.93. No analysis request or allowance decrement in the local checks. No private photos, receipt or report contents are committed.

All photos have EXIF orientation 1, original 1536 x 2048, working raster 1200 x 1600, and preview 900 x 1200. Landscape-oriented boards in photos 3 and 4 stay landscape within the portrait raster. Photo 5 is the opposite orientation from photo 1; no canonical rotation or cross-view marker reuse.

| Photo | Existing blueprint | Revised visible preview | Numbered candidate regions | Au? candidates | Ag locations |
|---|---|---|---:|---:|---:|
| 1 | Available | Original JPEG, byte-for-byte | 8 | 0 | 0 |
| 2 | Available | Original JPEG, byte-for-byte; reverse side | 0 | 0 | 0 |
| 3 | Withheld: empty PCB outline | Unmarked reference JPEG; blueprint remains unavailable | 0 | 0 | 0 |
| 4 | Available | Original JPEG, byte-for-byte | 4 | 0 | 0 |
| 5 | Available | Original JPEG, byte-for-byte | 5 | 0 | 0 |
| 6 | Withheld: empty PCB outline | Unmarked reference JPEG; blueprint remains unavailable | 0 | 0 | 0 |

All six entered board mode and did not trigger the single-frame block. Photo 1 status was ambiguous shape but did not block. Photos 3 and 6 were specifically withheld by board_region_mask, not the transport or browser. Photos 1, 4 and 5 show some background inclusion in the outline masks; the numbered boxes in the returned maps visually lie on the board, but classifications remain candidates. Do not weaken or claim full segmentation accuracy. The reverse-side photo contains no independently supported component markers. No metal content or assay claim; no fabricated Au/Ag.

The fallback runs only after single-frame guard passes and the outline is empty. It returns a re-encoded, orientation-preserving 1200px-max unmarked derivative, not the upload, with available:false, empty component_index, marker_count:0, distinct delivery_mode. No image is written to disk by the generator. Recovery audit accepts only that bounded JPEG at the existing exact preview path, with matching dimensions, no EXIF, empty marker index and outline guard. Private raw upload fields remain rejected. Multiple-board gate still withholds images. Prior annotated previews keep exactly their previous bytes. Browser shows distinct reference labels, no metal overlay, and original order/zoom. Existing reports without reference previews remain unavailable rather than inventing an image.

Local backend: 57/57 tests passed with actual pinned OpenCV (53 prior tests plus 4 new reference/rotation/protected recovery tests). Frontend Node checks passed; browser CI fixture extends six-view test to reference fallback. Staging deployment and live allowance test are separate verification steps; no production changes authorized.

## Live delivery observation (same evening, next UTC day)
The first normal-limit staging case paused for identity confirmation with no deduction, then confirmation returned HTTP 503. The staging ledger moved 0→1 and the exact receipt digest matched one completed reservation and encrypted report (1,574,765 bytes). This is a post-commit delivery failure, not an unsuccessful analysis or missing report. The RPC adapter had a five-second socket timeout for all RPCs, including the larger sealed-report transfer; the precise transport exception was not logged. The bounded timeout is extended to 25 seconds exclusively for the protected report write and limited read, with no write retry. Browser recovery's bounded timeout is extended to 35 seconds to allow server transport and response parsing. Ordinary reservation and health calls remain at five seconds. All 53 original and five added backend tests passed (58 total), with pinned OpenCV, NumPy and Pillow. No production changes. Next live case is explicitly approved by Jerry; temporary staging-only limit 2, restore 1, no ledger reset.
