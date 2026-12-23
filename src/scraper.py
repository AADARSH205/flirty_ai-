"""Profile scraper with multi-scroll extraction and image compression."""
from __future__ import annotations

import base64
import hashlib
import random
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image

# Optional OCR import
try:
    import pytesseract
    HAS_TESSERACT = True
except ImportError:
    HAS_TESSERACT = False

from .config_loader import Config, ScrapingConfig
from .device import DeviceManager


@dataclass
class ScrapedProfile:
    texts: list[str]
    images_b64: list[str]
    profile_hash: str
    raw_xml: str


class ProfileScraper:
    """Scrapes profiles with multi-scroll, deduplication, and image compression."""

    def __init__(self, device: DeviceManager, config: Config, app_selectors: dict[str, Any]):
        self.device = device
        self.config = config
        self.scraping_cfg = config.scraping
        self.ignore_texts = set(app_selectors.get("ignore_texts", []))
        self.use_ocr = getattr(config, 'use_ocr', False) and HAS_TESSERACT

    def scrape_profile(self) -> ScrapedProfile:
        """Scrape current profile with multi-scroll. Preserves top-to-bottom visual order."""
        all_texts = []  # List to preserve order
        seen_texts = set()  # For deduplication while preserving order
        all_images_b64 = []
        prev_text_hash = ""
        stable_count = 0

        for step in range(self.scraping_cfg.scroll_steps):
            # Capture screenshot
            screenshot = self.device.screenshot()
            img_b64 = self._compress_image(screenshot)
            all_images_b64.append(img_b64)

            # Extract text from current hierarchy (in visual order)
            hierarchy = self.device.dump_hierarchy()
            texts = self._extract_texts_ordered(hierarchy)
            
            # Also extract text from screenshot using OCR if enabled
            if self.use_ocr:
                ocr_texts = self._extract_texts_ocr(screenshot)
                for text in ocr_texts:
                    if text not in seen_texts:
                        seen_texts.add(text)
                        texts.append(text)
            
            # Deduplicate while preserving order
            for text in texts:
                if text not in seen_texts:
                    seen_texts.add(text)
                    all_texts.append(text)

            # Create hash of extracted texts only (ignores dynamic UI chrome)
            current_text_hash = hashlib.sha256("\n".join(sorted(texts)).encode()).hexdigest()[:16]
            
            # Compute text hash to detect end of profile (more stable than full XML)
            if current_text_hash == prev_text_hash:
                stable_count += 1
                if stable_count >= 2:
                    break
            else:
                stable_count = 0
            prev_text_hash = current_text_hash

            # Dwell before next scroll (except last iteration)
            if step < self.scraping_cfg.scroll_steps - 1:
                dwell = random.uniform(
                    self.scraping_cfg.scroll_dwell_min_sec,
                    self.scraping_cfg.scroll_dwell_max_sec
                )
                time.sleep(dwell)
                self.device.human_scroll_down()

        # Create profile hash from combined texts (sorted for consistent hash)
        profile_text = "\n".join(sorted(all_texts))
        profile_hash = hashlib.sha256(profile_text.encode()).hexdigest()[:16]

        return ScrapedProfile(
            texts=all_texts,  # Preserve visual order
            images_b64=all_images_b64[:self.config.ollama.max_images],
            profile_hash=profile_hash,
            raw_xml=hierarchy,
        )

    def _extract_texts_ordered(self, hierarchy: str) -> list[str]:
        """Extract text/content-desc from hierarchy in top-to-bottom visual order."""
        texts = []
        root = ET.fromstring(hierarchy)

        def visit(node: ET.Element):
            for attr in ("text", "content-desc"):
                val = node.get(attr, "").strip()
                if val and val not in self.ignore_texts and len(val) > 1:
                    if not self._is_ui_chrome(val):
                        texts.append(val)
            for child in node:
                visit(child)

        visit(root)
        return texts

    def _extract_texts_ocr(self, image: Image.Image) -> list[str]:
        """Extract text from screenshot using Tesseract OCR."""
        if not self.use_ocr:
            return []
        
        try:
            # Preprocess image for better OCR
            # Convert to grayscale
            gray = image.convert('L')
            # Increase contrast
            from PIL import ImageEnhance
            enhancer = ImageEnhance.Contrast(gray)
            gray = enhancer.enhance(2.0)
            # Resize for better OCR (2x)
            gray = gray.resize((gray.width * 2, gray.height * 2), Image.Resampling.LANCZOS)
            
            # Run OCR
            text = pytesseract.image_to_string(gray, config='--psm 6')
            
            # Parse and clean OCR results
            lines = [line.strip() for line in text.split('\n') if line.strip()]
            valid_texts = []
            for line in lines:
                if len(line) > 2 and line not in self.ignore_texts:
                    if not self._is_ui_chrome(line):
                        valid_texts.append(line)
            return valid_texts
        except Exception:
            # OCR failed silently
            return []

    def _is_ui_chrome(self, text: str) -> bool:
        """Heuristic to filter out UI chrome text."""
        chrome_patterns = [
            r"^\d+[km]?$",  # Numbers like "5k", "100"
            r"^[•·●○◆◇]$",  # Bullet points
            r"^[↑↓←→↗↘↙↖]$",  # Arrows
            r"^[🏠🔔💬👤⚙️🔍📷🎥🎵📍📅⏰]$",  # Single emoji icons
        ]
        import re
        for pattern in chrome_patterns:
            if re.match(pattern, text):
                return True
        return False

    def _compress_image(self, image: Image.Image) -> str:
        """Resize and compress image to JPEG base64."""
        max_width = self.config.ollama.image_max_width
        quality = self.config.ollama.image_jpeg_quality

        # Resize maintaining aspect ratio
        if image.width > max_width:
            ratio = max_width / image.width
            new_height = int(image.height * ratio)
            image = image.resize((max_width, new_height), Image.Resampling.LANCZOS)

        # Convert to RGB if needed
        if image.mode in ("RGBA", "P"):
            image = image.convert("RGB")

        # Compress to JPEG
        buffer = BytesIO()
        image.save(buffer, format="JPEG", quality=quality, optimize=True)
        buffer.seek(0)

        return base64.b64encode(buffer.read()).decode("utf-8")