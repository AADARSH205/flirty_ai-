"""UI Inspector for debugging Hinge/Bumble selectors."""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from rich.console import Console
from rich.table import Table

from .device import DeviceManager


class UIInspector:
    """Dumps clickable UI nodes and generates debug overlay."""

    def __init__(self, device: DeviceManager):
        self.device = device
        self.console = Console()

    def inspect(self, output_path: Path = Path("debug_overlay.png")) -> None:
        """Dump clickable nodes and save annotated screenshot."""
        if not self.device.d:
            self.console.print("[red]Device not connected[/red]")
            return

        # Take screenshot
        screenshot = self.device.screenshot()
        width, height = screenshot.size

        # Dump hierarchy
        hierarchy = self.device.dump_hierarchy()
        root = ET.fromstring(hierarchy)

        # Find clickable nodes
        clickable_nodes = []
        self._collect_clickable_nodes(root, clickable_nodes)

        # Draw overlay
        overlay = self._draw_overlay(screenshot, clickable_nodes)
        overlay.save(output_path)
        self.console.print(f"[green]Saved debug overlay to {output_path}[/green]")

        # Print table
        self._print_table(clickable_nodes)

    def _collect_clickable_nodes(self, node: ET.Element, result: list[dict[str, Any]], index: int = 0) -> int:
        """Recursively collect clickable nodes with index."""
        clickable = node.get("clickable", "false") == "true"
        long_clickable = node.get("long-clickable", "false") == "true"
        focusable = node.get("focusable", "false") == "true"
        enabled = node.get("enabled", "true") == "true"

        if (clickable or long_clickable or focusable) and enabled:
            bounds_str = node.get("bounds", "")
            if bounds_str:
                match = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", bounds_str)
                if match:
                    x1, y1, x2, y2 = map(int, match.groups())
                    if x2 > x1 and y2 > y1:  # Valid bounds
                        result.append({
                            "index": index,
                            "resource_id": node.get("resource-id", ""),
                            "content_desc": node.get("content-desc", ""),
                            "text": node.get("text", ""),
                            "class": node.get("class", ""),
                            "bounds": (x1, y1, x2, y2),
                            "clickable": clickable,
                            "long_clickable": long_clickable,
                        })
                        index += 1

        for child in node:
            index = self._collect_clickable_nodes(child, result, index)
        return index

    def _draw_overlay(self, screenshot: Image.Image, nodes: list[dict[str, Any]]) -> Image.Image:
        """Draw numbered bounding boxes on screenshot."""
        overlay = screenshot.copy()
        draw = ImageDraw.Draw(overlay)

        # Try to load a font
        try:
            font = ImageFont.truetype("/System/Library/Fonts/Helvetica.ttc", 14)
        except Exception:
            font = ImageFont.load_default()

        for node in nodes:
            x1, y1, x2, y2 = node["bounds"]
            idx = node["index"]

            # Draw red bounding box
            draw.rectangle([x1, y1, x2, y2], outline="red", width=3)

            # Draw index label background
            label = str(idx)
            bbox = draw.textbbox((0, 0), label, font=font)
            label_w = bbox[2] - bbox[0]
            label_h = bbox[3] - bbox[1]

            label_x = max(0, x1 - label_w - 4)
            label_y = max(0, y1 - label_h - 4)

            draw.rectangle(
                [label_x, label_y, label_x + label_w + 4, label_y + label_h + 4],
                fill="red"
            )
            draw.text((label_x + 2, label_y + 2), label, fill="white", font=font)

        return overlay

    def _print_table(self, nodes: list[dict[str, Any]]) -> None:
        """Print clickable nodes as rich table."""
        table = Table(title="Clickable UI Nodes", show_header=True, header_style="bold magenta")
        table.add_column("#", style="cyan", width=4)
        table.add_column("Resource ID", style="green", max_width=40)
        table.add_column("Content Desc", style="yellow", max_width=30)
        table.add_column("Text", style="blue", max_width=30)
        table.add_column("Class", style="magenta", max_width=30)
        table.add_column("Bounds", style="white", max_width=30)
        table.add_column("Clickable", style="red", width=10)

        for node in nodes:
            bounds = node["bounds"]
            bounds_str = f"[{bounds[0]},{bounds[1]}][{bounds[2]},{bounds[3]}]"
            table.add_row(
                str(node["index"]),
                node["resource_id"] or "-",
                (node["content_desc"][:28] + "..") if len(node["content_desc"]) > 30 else node["content_desc"] or "-",
                (node["text"][:28] + "..") if len(node["text"]) > 30 else node["text"] or "-",
                (node["class"][:28] + "..") if len(node["class"]) > 30 else node["class"] or "-",
                bounds_str,
                "✓" if node["clickable"] else "✗"
            )

        self.console.print(table)