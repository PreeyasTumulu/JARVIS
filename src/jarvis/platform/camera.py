"""One picture from the PC's camera (Phase 59). The camera is on only while that takes."""

from __future__ import annotations

import asyncio
from pathlib import Path

WARM_UP_S = 1.0  # the first pictures of a camera that was off are dark


class CameraError(Exception):
    """Something to tell the user."""


async def take_picture(path: Path) -> None:
    from winrt.windows.media.capture import (
        MediaCapture,
        MediaCaptureInitializationSettings,
        StreamingCaptureMode,
    )
    from winrt.windows.media.mediaproperties import ImageEncodingProperties
    from winrt.windows.storage import CreationCollisionOption, StorageFolder

    settings = MediaCaptureInitializationSettings()
    settings.streaming_capture_mode = StreamingCaptureMode.VIDEO  # not the microphone
    camera = MediaCapture()
    try:
        try:
            await camera.initialize_with_settings_async(settings)
        except PermissionError as exc:
            raise CameraError(
                "Windows does not let apps use the camera (Settings, Privacy, Camera)."
            ) from exc
        except OSError as exc:
            raise CameraError("I can't reach a camera. Is one connected and free?") from exc
        await asyncio.sleep(WARM_UP_S)
        folder = await StorageFolder.get_folder_from_path_async(str(path.parent))
        file = await folder.create_file_async(
            path.name, CreationCollisionOption.GENERATE_UNIQUE_NAME
        )
        await camera.capture_photo_to_storage_file_async(
            ImageEncodingProperties.create_jpeg(), file
        )
    finally:
        camera.close()
