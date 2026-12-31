# Hover Stage143: locate recognized screen text

This is a local **preview-only** guidance tool, not native desktop input or arbitrary model-generated coordinates. The existing ordinary OCR text path remains default. Use the Stage141-derived isolated preview launcher. Explicitly share one non-sensitive window, enable your existing local OCR, and choose whole-window or Stage142 exact selected-area capture. For a location result, tick **Also return recognized line positions for preview highlighting (local OCR only)** before the separate Read confirmation. This opt-in resets for every read. Plain text does not require it.

When bounded line locations are available, the chat result lists recognized OCR lines. Choose **Locate: [recognized text]** within 15 seconds, once per OCR result. Hover reopens its live preview, rechecks the exact selected image/crop fingerprint, same shared track/scope, resolution, current chat, and OCR engine, and draws a rectangle around the measured line only. The encoded OCR image's pixel bounds are transformed back to source-window coordinates (including crop offset and downscale), then to the contained video rectangle with letterbox and relative offset. No marker is placed if metadata or freshness fails. A marker is cleared in at most six seconds, when the selected pixels or preview geometry change, on Stop, drawer close, source change, explicit Clear, and stale or failed checks. A crop marker only samples the previously chosen crop; it cannot detect unrelated changes outside the crop. Browser window selection provides a track and surface type, not independently authenticated HWND identity. OCR itself may misread characters, miss lines or estimate imperfect bounding boxes; inspect the original screen.

No model request, account, microphone, extra capture permission, native cursor/input or desktop overlay is added. OCR data is untrusted, plain text and ephemeral result UI, not silently transferred to chat history/model/provider. Location layout adds only an optional exact-schema field on existing authenticated OCR route; same bounded image, request ID, encoded-frame SHA-256, engine and pixel dimensions must match. No additional OCR call for marking. The original local OCR request remains unchanged when unchecked. No fallback to a second engine/model.

## Engine support

- Tesseract: uses its documented TSV word pixel geometry, unioned into bounded lines, with strict size/text/coordinate validation. Existing Linux installation tested on generated crop over authenticated HTTP; Windows Tesseract is not established.
- Built-in Windows.Media.Ocr: new optional native candidate uses fixed WinRT worker and OcrLine.Words/OcrWord.BoundingRect, only if documented TextAngle is exactly zero (null/non-zero withholds positions). No new install. Injected dummy worker tests verify protocol/rounding/refusal, not real WinRT execution. Actual Windows layout/native selected-window preview require fresh separate consent and proof. If layout is unavailable, the user may untick and request the existing plain OCR route; no automatic retry or fallback.

Primary references reviewed Dec29 2026:
- https://tesseract-ocr.github.io/tessdoc/Command-Line-Usage
- https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrword
- https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrresult.textangle
- https://learn.microsoft.com/en-us/uwp/api/windows.media.ocr.ocrline.words

## Verification

From extracted source, run existing `python -B -m unittest -v test_hover_ocr_geometry` and `node ui_state_check.js` plus the standard `python -B run_offline_tests.py`. Existing Linux Tesseract and Pillow tests use generated images only, no native window, model, provider or accounts. UI tests exercise actual script handlers through synthetic DOM, capture/canvas and networking fixture, not actual browser rendering or a Windows screen.
