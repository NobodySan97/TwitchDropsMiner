from __future__ import annotations

import asyncio
from pathlib import Path
from datetime import datetime, timedelta, timezone

import io
from typing import Dict, TypedDict, NewType, TYPE_CHECKING

import aiohttp

from utils import json_load, json_save
from constants import URLType, CACHE_PATH, CACHE_DB

from PIL import Image as Image_module
from PIL.ImageTk import PhotoImage


if TYPE_CHECKING:
    from gui import GUIManager
    from PIL.Image import Image
    from typing_extensions import TypeAlias


ImageHash = NewType("ImageHash", str)
ImageSize: TypeAlias = "tuple[int, int]"


class ExpiringHash(TypedDict):
    hash: ImageHash
    expires: datetime


Hashes = Dict[URLType, ExpiringHash]
default_database: Hashes = {}


class ImageCache:
    LIFETIME = timedelta(days=7)

    def __init__(self, manager: GUIManager) -> None:
        self._root = manager._root
        self._twitch = manager._twitch
        cleanup: bool = False
        CACHE_PATH.mkdir(parents=True, exist_ok=True)
        loaded_hashes = json_load(CACHE_DB, None, merge=False)
        if not isinstance(loaded_hashes, dict):
            # if we can't load the mapping file, delete all existing files,
            # then reinitialize the image cache anew
            cleanup = True
            self._hashes = default_database.copy()
        else:
            self._hashes = loaded_hashes
        self._images: dict[ImageHash, Image] = {}
        self._photos: dict[tuple[ImageHash, ImageSize], PhotoImage] = {}
        self._lock = asyncio.Lock()
        self._net_sem = asyncio.Semaphore(16)
        self._inflight: dict[URLType, asyncio.Future[tuple[ImageHash, Image] | None]] = {}
        self._altered: bool = False
        # cleanup the URLs
        hash_counts: dict[ImageHash, int] = {}
        now = datetime.now(timezone.utc)
        for url, hash_dict in list(self._hashes.items()):
            if not isinstance(hash_dict, dict) or "hash" not in hash_dict or "expires" not in hash_dict:
                del self._hashes[url]
                self._altered = True
                continue
            img_hash = hash_dict["hash"]
            if img_hash not in hash_counts:
                hash_counts[img_hash] = 0
            if not isinstance(hash_dict["expires"], datetime) or now >= hash_dict["expires"]:
                del self._hashes[url]
                self._altered = True
            else:
                hash_counts[img_hash] += 1
        for img_hash, count in hash_counts.items():
            if count == 0:
                # hashes come with an extension already
                CACHE_PATH.joinpath(img_hash).unlink(missing_ok=True)
                # NOTE: The hashes are deleted from self._hashes above
        if cleanup:
            # This cleanups the cache folder from unused PNG files
            orphans = [
                file.name for file in CACHE_PATH.glob("*.png") if file.name not in hash_counts
            ]
            for filename in orphans:
                CACHE_PATH.joinpath(filename).unlink(missing_ok=True)

    def save(self, *, force: bool = False) -> None:
        if self._altered or force:
            json_save(CACHE_DB, self._hashes, sort=True)
            self._altered = False

    def _new_expires(self) -> datetime:
        return datetime.now(timezone.utc) + self.LIFETIME

    def _hash(self, image: Image) -> ImageHash:
        pixel_data = list(
            image.resize((10, 10), Image_module.Resampling.LANCZOS).convert('L').getdata()
        )
        avg_pixel = sum(pixel_data) / len(pixel_data)
        bits = ''.join('1' if px >= avg_pixel else '0' for px in pixel_data)
        return ImageHash(f"{int(bits, 2):025x}.png")

    @staticmethod
    def _open_cached_image_sync(path: Path) -> Image | None:
        try:
            loaded = Image_module.open(path)
            loaded.load()
            return loaded
        except (FileNotFoundError, Image_module.UnidentifiedImageError, OSError):
            return None

    def _decode_hash_save_sync(self, raw_bytes: bytes) -> tuple[ImageHash, Image] | None:
        try:
            loaded = Image_module.open(io.BytesIO(raw_bytes))
            loaded.load()
            img_hash = self._hash(loaded)
            loaded.save(CACHE_PATH / img_hash)
            return img_hash, loaded
        except Exception:
            return None

    @staticmethod
    def _resize_image_sync(image: Image, size: ImageSize) -> Image:
        if image.size == size:
            return image
        try:
            return image.resize(size, Image_module.Resampling.LANCZOS)
        except OSError:
            return Image_module.new("RGB", size, (255, 255, 255))

    def _prune_caches_locked(self) -> None:
        if len(self._images) > 512:
            for k in list(self._images.keys())[:64]:
                del self._images[k]
        if len(self._photos) > 512:
            for k in list(self._photos.keys())[:64]:
                del self._photos[k]

    async def get(self, url: URLType, size: ImageSize | None = None) -> PhotoImage:
        if not url:
            image = Image_module.new("RGBA", (10, 10), (0, 0, 0, 0))
            if size is None:
                size = (10, 10)
            photo_key = (ImageHash("empty.png"), size)
            async with self._lock:
                if photo_key in self._photos:
                    return self._photos[photo_key]
            resized = await asyncio.to_thread(self._resize_image_sync, image, size)
            async with self._lock:
                if photo_key in self._photos:
                    return self._photos[photo_key]
                photo = PhotoImage(master=self._root, image=resized)
                self._photos[photo_key] = photo
                return photo

        # 1. Fast in-memory cache check under lock
        inflight_fut: asyncio.Future[tuple[ImageHash, Image] | None] | None = None
        is_owner = False
        async with self._lock:
            img_hash: ImageHash | None = self._hashes.get(url, {}).get("hash")  # type: ignore[assignment]
            image: Image | None = None
            if img_hash:
                self._hashes[url]["expires"] = self._new_expires()
                image = self._images.get(img_hash)
            if image is not None:
                target_size = size if size is not None else image.size
                photo_key = (img_hash, target_size)  # type: ignore[arg-type]
                if photo_key in self._photos:
                    photo = self._photos.pop(photo_key)
                    self._photos[photo_key] = photo
                    return photo

        # 2. Load from disk off the event loop if hashed on disk
        if image is None and img_hash:
            loaded = await asyncio.to_thread(self._open_cached_image_sync, CACHE_PATH / img_hash)
            if loaded is not None:
                async with self._lock:
                    image = self._images.setdefault(img_hash, loaded)
                    self._prune_caches_locked()

        # 3. Network fetch deduplicated per URL & capped by semaphore
        if image is None:
            async with self._lock:
                # Re-check in case another task completed while we waited
                cached_hash: ImageHash | None = self._hashes.get(url, {}).get("hash")  # type: ignore[assignment]
                if cached_hash and cached_hash in self._images:
                    img_hash = cached_hash
                    image = self._images[cached_hash]
                else:
                    inflight_fut = self._inflight.get(url)
                    if inflight_fut is None:
                        inflight_fut = asyncio.get_running_loop().create_future()
                        self._inflight[url] = inflight_fut
                        is_owner = True

            if image is None:
                if is_owner:
                    result: tuple[ImageHash, Image] | None = None
                    try:
                        raw_bytes: bytes | None = None
                        async with self._net_sem:
                            session = await self._twitch.get_session()
                            timeout = aiohttp.ClientTimeout(total=4.0)
                            proxy = self._twitch.settings.proxy
                            proxy_url = str(proxy) if proxy and proxy.host else None
                            async with session.get(url, timeout=timeout, proxy=proxy_url) as response:
                                if response.status == 200:
                                    raw_bytes = await response.read()
                        if raw_bytes:
                            result = await asyncio.to_thread(self._decode_hash_save_sync, raw_bytes)
                        if result is not None:
                            new_hash, new_img = result
                            async with self._lock:
                                self._images[new_hash] = new_img
                                self._hashes[url] = {
                                    "hash": new_hash,
                                    "expires": self._new_expires(),
                                }
                                self._altered = True
                                self._prune_caches_locked()
                    except Exception:
                        result = None
                    finally:
                        async with self._lock:
                            self._inflight.pop(url, None)
                        if not inflight_fut.done():
                            inflight_fut.set_result(result)
                else:
                    result = await inflight_fut

                if result is not None:
                    img_hash, image = result
                else:
                    img_hash = ImageHash("fallback.png")
                    image = Image_module.new("RGBA", (10, 10), (0, 0, 0, 0))

        target_size = size if size is not None else image.size
        assert img_hash is not None
        photo_key = (img_hash, target_size)

        async with self._lock:
            if photo_key in self._photos:
                photo = self._photos.pop(photo_key)
                self._photos[photo_key] = photo
                return photo

        # 4. Resize off the event loop, then create PhotoImage on the main Tk thread
        resized = await asyncio.to_thread(self._resize_image_sync, image, target_size)
        async with self._lock:
            if photo_key in self._photos:
                photo = self._photos.pop(photo_key)
                self._photos[photo_key] = photo
                return photo
            self._photos[photo_key] = photo = PhotoImage(master=self._root, image=resized)
            self._prune_caches_locked()
            return photo
