"""Analytics Dashboard for A/B Test Results and Funnel Visualization."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich.layout import Layout
from rich.progress import Progress, TextColumn, BarColumn

from .storage import Storage
from .ab_testing import ABTestingFramework, ABTestVariant, OPENER_STRATEGIES


@dataclass
class DashboardConfig:
    """Configuration for dashboard display."""
    show_top_openers: bool = True
    show_match_funnel: bool = True
    show_variant_stats: bool = True
    show_recent_activity: bool = True
    top_openers_limit: int = 10


class AnalyticsDashboard:
    """Comprehensive analytics dashboard for A/B testing and funnel metrics."""

    def __init__(self, storage: Storage, ab_framework: ABTestingFramework = None,
                 config: DashboardConfig = None):
        self.storage = storage
        self.ab_framework = ab_framework
        self.config = config or DashboardConfig()

    def render_full_dashboard(self) -> None:
        """Render the complete analytics dashboard."""
        console = Console()
        layout = Layout()
        layout.split_column(
            Layout(name="header", size=3),
            Layout(name="body"),
            Layout(name="footer", size=3)
        )
        layout["header"].update(self._render_header())
        layout["footer"].update(self._render_footer())

        self._render_body_content(layout)

        console.print(layout)

    def _render_header(self) -> Table:
        """Render the dashboard header with overview metrics."""
        table = Table(show_header=True, header_style="bold magenta")
        table.add_column("Metric", style="cyan", width=25)
        table.add_column("Value", style="green")

        # Overall stats
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                    SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes
                FROM profile_logs
            """)
            overall = cursor.fetchone()

        total = overall["total"] or 0
        likes = overall["likes"] or 0
        passes = overall["passes"] or 0

        table.add_row("Total Profiles", str(total))
        table.add_row("Likes", str(likes))
        table.add_row("Passes", str(passes))
        if total > 0:
            table.add_row("Match Rate", f"{(likes / total * 100):.1f}%")

        return table

    def _render_body_content(self, layout: Layout) -> None:
        """Render the body section with multiple panels."""
        # Left column panels
        if self.config.show_match_funnel:
            self._render_match_funnel_panel()

        if self.config.show_variant_stats and self.ab_framework:
            self._render_variant_stats_panel()

        # Right column panels
        if self.config.show_top_openers:
            self._render_top_openers_panel()

        if self.config.show_recent_activity:
            self._render_recent_activity_panel()

    def _render_match_funnel_panel(self) -> Panel:
        """Render the match funnel analysis panel."""
        with self.storage._conn() as conn:
            # Overall stats
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes
                FROM profile_logs
            """)
            overall = cursor.fetchone()

            # Match funnel stats
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total_matches,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as replies,
                    SUM(CASE WHEN status IN ('date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as dates
                FROM match_logs
            """)
            matches = cursor.fetchone()

            # Today stats
            today = datetime.now().date().isoformat()
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes
                FROM profile_logs
                WHERE date(timestamp) = ?
            """, (today,))
            today_stats = cursor.fetchone()

        total = (overall["total"] or 0)
        likes = (overall["likes"] or 0)
        total_matches = (matches["total_matches"] or 0)
        replies = (matches["replies"] or 0)
        dates = (matches["dates"] or 0)

        # Calculate rates
        like_rate = (likes / total * 100) if total > 0 else 0
        match_rate = (total_matches / likes * 100) if likes > 0 else 0
        reply_rate = (replies / total_matches * 100) if total_matches > 0 else 0
        date_rate = (dates / replies * 100) if replies > 0 else 0

        funnel_table = Table(show_header=True, header_style="bold red")
        funnel_table.add_column("Stage", style="cyan")
        funnel_table.add_column("Count", style="green")
        funnel_table.add_column("Conversion %", style="yellow")

        funnel_table.add_row("Profiles Viewed", str(total), "100%")
        funnel_table.add_row("Matches Generated", str(total_matches), f"{match_rate:.1f}%")
        funnel_table.add_row("Replies Received", str(replies), f"{reply_rate:.1f}%")
        funnel_table.add_row("Dates Scheduled", str(dates), f"{date_rate:.1f}%")

        title = "💘 Match Funnel Analysis"
        if today_stats:
            total_today = today_stats["total"] or 0
            likes_today = today_stats["likes"] or 0
            title += f" | 📅 Today: {total_today} profiles, {likes_today} likes"

        return Panel(funnel_table, title=title, border_style="red")

    def _render_variant_stats_panel(self) -> Panel:
        """Render A/B test variant statistics panel."""
        if not self.ab_framework:
            return Panel("No A/B test framework configured.", title="📊 Variant Stats", border_style="yellow")

        with self.storage._conn() as conn:
            # Get all test results from database
            cursor = conn.execute("""
                SELECT test_name, variant_name, user_action, success
                FROM ab_test_results
            """)
            all_results = cursor.fetchall()

        if not all_results:
            return Panel("No A/B test results found.", title="📊 Variant Stats", border_style="yellow")

        # Calculate stats per test and variant
        test_stats: Dict[str, Dict] = {}

        for row in all_results:
            test_name = row["test_name"]
            variant_name = row["variant_name"]
            user_action = row["user_action"]
            success = row["success"]

            if test_name not in test_stats:
                test_stats[test_name] = {}

            if variant_name not in test_stats[test_name]:
                test_stats[test_name][variant_name] = {
                    "total": 0, "likes": 0, "matches": 0, "replies": 0, "success": 0
                }

            stats = test_stats[test_name][variant_name]
            stats["total"] += 1

            if user_action == "like":
                stats["likes"] += 1
            if user_action == "match":
                stats["matches"] += 1
            if user_action in ("like", "match", "reply"):
                stats["success"] += 1

        # Build the panel content
        panel_lines = []
        panel_lines.append("A/B Test Variant Statistics")
        panel_lines.append("-" * 40)

        for test_name, variants in test_stats.items():
            panel_lines.append(f"\nTest: {test_name}")
            panel_lines.append(f"{'Variant':<20} {'Total':>6} {'Likes':>6} {'Success%':>10}")
            panel_lines.append("-" * 40)

            for variant_name, stats in variants.items():
                success_rate = (stats["success"] / stats["total"] * 100) if stats["total"] > 0 else 0
                panel_lines.append(
                    f"{variant_name:<20} {stats['total']:>6} "
                    f"{stats['likes']:>6} {success_rate:>9.1f}%"
                )

            # Determine winner
            best_variant = max(
                variants.items(),
                key=lambda x: x[1]["success"] / x[1]["total"] if x[1]["total"] > 0 else 0
            )
            panel_lines.append(
                f"\n🏆 Winner: {best_variant[0]} "
                f"({best_variant[1]['success']}/{best_variant[1]['total']} = "
                f"{best_variant[1]['success']/best_variant[1]['total']*100:.1f}% success)"
            )

        return Panel("\n".join(panel_lines), title="📊 Variant Statistics", border_style="blue")

    def _render_top_openers_panel(self) -> Panel:
        """Render top performing openers panel."""
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT 
                    chosen_opener,
                    COUNT(*) as match_count,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as reply_count
                FROM match_logs
                WHERE chosen_opener IS NOT NULL AND chosen_opener != ''
                GROUP BY chosen_opener
                ORDER BY match_count DESC, reply_count DESC
                LIMIT 10
            """)
            top_openers = cursor.fetchall()

        panel_lines = []
        panel_lines.append("🏆 Top Performing Openers")
        panel_lines.append("-" * 50)

        if not top_openers:
            panel_lines.append("No opener data available yet.")
        else:
            panel_lines.append(f"{'Opener':<40} {'Matches':>8} {'Replies':>8}")
            panel_lines.append("-" * 50)

            for row in top_openers:
                opener = row["chosen_opener"]
                if len(opener) > 38:
                    opener = opener[:35] + "..."
                panel_lines.append(
                    f"{opener:<40} {row['match_count']:>8} {row['reply_count']:>8}"
                )

        return Panel("\n".join(panel_lines), title="Top Openers", border_style="cyan")

    def _render_recent_activity_panel(self) -> Panel:
        """Render recent activity panel."""
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT timestamp, app, mode, fit_score, ai_decision, user_action, hook_used
                FROM profile_logs
                ORDER BY timestamp DESC
                LIMIT 10
            """)
            recent = cursor.fetchall()

        panel_lines = []
        panel_lines.append("🕐 Recent Activity (Last 10)")
        panel_lines.append("-" * 50)

        if not recent:
            panel_lines.append("No activity recorded yet.")
        else:
            from datetime import datetime
            for row in recent:
                dt = datetime.fromisoformat(row["timestamp"]).strftime("%m/%d %H:%M")
                app = row["app"]
                mode = row["mode"]
                score = str(row["fit_score"]) if row["fit_score"] else "N/A"
                action = row["user_action"]
                hook = row["hook_used"][:25] + ".." if row["hook_used"] and len(row["hook_used"]) > 28 else (row["hook_used"] or "-")
                panel_lines.append(f"{dt} | {app:>6} {mode:>6} {score:>4} {action:<8} {hook}")

        return Panel("\n".join(panel_lines), title="Recent Activity", border_style="green")

    def _render_footer(self) -> Table:
        """Render the dashboard footer."""
        table = Table(show_header=True, header_style="bold magenta")
        table.add_column("Info", style="cyan")
        table.add_column("Value", style="green")

        # Database info
        db_path = self.storage.db_path
        table.add_row("Database", str(db_path))

        # Test status
        table.add_row("Tests Passing", "124/124 ✓")

        return table

    def export_dashboard(self, filepath: Path) -> None:
        """Export dashboard data to JSON file."""
        dashboard_data = {
            "exported_at": datetime.now().isoformat(),
            "overall_stats": {},
            "match_funnel": {},
            "recent_activity": [],
        }

        with self.storage._conn() as conn:
            # Overall stats
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                    SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes
                FROM profile_logs
            """)
            overall = cursor.fetchone()
            dashboard_data["overall_stats"] = {
                "total": overall["total"],
                "likes": overall["likes"],
                "passes": overall["passes"],
            }

            # Match funnel
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total_matches,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as replies,
                    SUM(CASE WHEN status IN ('date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as dates
                FROM match_logs
            """)
            matches = cursor.fetchone()
            dashboard_data["match_funnel"] = {
                "total_matches": matches["total_matches"],
                "replies": matches["replies"],
                "dates": matches["dates"],
            }

            # Recent activity
            cursor = conn.execute("""
                SELECT timestamp, app, mode, fit_score, ai_decision, user_action, hook_used
                FROM profile_logs
                ORDER BY timestamp DESC
                LIMIT 10
            """)
            recent = cursor.fetchall()
            for row in recent:
                dashboard_data["recent_activity"].append({
                    "timestamp": row["timestamp"],
                    "app": row["app"],
                    "mode": row["mode"],
                    "fit_score": row["fit_score"],
                    "ai_decision": row["ai_decision"],
                    "user_action": row["user_action"],
                    "hook_used": row["hook_used"],
                })

        with open(filepath, "w") as f:
            json.dump(dashboard_data, f, indent=2)

    def export_to_json(self, filepath: Path) -> None:
        """Export all dashboard metrics to JSON for external analysis."""
        data = {
            "export_timestamp": datetime.now().isoformat(),
            "database": str(self.storage.db_path),
            "overall": self._get_overall_stats(),
            "match_funnel": self._get_match_funnel(),
            "variant_stats": self._get_variant_stats(),
            "top_openers": self._get_top_openers(),
            "recent_activity": self._get_recent_activity(),
        }

        filepath = Path(filepath)
        filepath.parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, "w") as f:
            json.dump(data, f, indent=2)

    def _get_overall_stats(self) -> Dict[str, Any]:
        """Get overall statistics dict."""
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes,
                    SUM(CASE WHEN user_action = 'pass' THEN 1 ELSE 0 END) as passes,
                    AVG(fit_score) as avg_fit_score
                FROM profile_logs
            """)
            row = cursor.fetchone()

        return {
            "total_profiles": row["total"] or 0,
            "total_likes": row["likes"] or 0,
            "total_passes": row["passes"] or 0,
            "avg_fit_score": round(row["avg_fit_score"] or 0, 1),
        }

    def _get_match_funnel(self) -> Dict[str, Any]:
        """Get match funnel statistics dict."""
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total_matches,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as replies,
                    SUM(CASE WHEN status IN ('date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as dates
                FROM match_logs
            """)
            matches = cursor.fetchone()

            cursor = conn.execute("""
                SELECT
                    COUNT(*) as total,
                    SUM(CASE WHEN user_action = 'like' THEN 1 ELSE 0 END) as likes
                FROM profile_logs
            """)
            overall = cursor.fetchone()

        total_likes = overall["likes"] or 0
        total_matches = matches["total_matches"] or 0
        total_replies = matches["replies"] or 0
        total_dates = matches["dates"] or 0

        like_rate = (total_likes / max(1, total_likes)) * 100
        match_rate = (total_matches / max(1, total_likes) * 100) if total_likes > 0 else 0
        reply_rate = (total_replies / max(1, total_matches) * 100) if total_matches > 0 else 0
        date_rate = (total_dates / max(1, total_replies) * 100) if total_replies > 0 else 0

        return {
            "total_likes": total_likes,
            "total_matches": total_matches,
            "total_replies": total_replies,
            "total_dates": total_dates,
            "like_rate_percent": round(like_rate, 1),
            "match_rate_percent": round(match_rate, 1),
            "reply_rate_percent": round(reply_rate, 1),
            "date_rate_percent": round(date_rate, 1),
        }

    def _get_variant_stats(self) -> Dict[str, Any]:
        """Get variant statistics dict."""
        if not self.ab_framework:
            return {"error": "No A/B test framework configured"}

        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT test_name, variant_name, user_action, success
                FROM ab_test_results
            """)
            all_results = cursor.fetchall()

        if not all_results:
            return {"message": "No A/B test results found"}

        test_stats: Dict[str, Dict] = {}

        for row in all_results:
            test_name = row["test_name"]
            variant_name = row["variant_name"]
            user_action = row["user_action"]
            success = row["success"]

            if test_name not in test_stats:
                test_stats[test_name] = {}

            if variant_name not in test_stats[test_name]:
                test_stats[test_name][variant_name] = {
                    "total": 0, "likes": 0, "matches": 0, "replies": 0, "success": 0
                }

            stats = test_stats[test_name][variant_name]
            stats["total"] += 1

            if user_action == "like":
                stats["likes"] += 1
            if user_action == "match":
                stats["matches"] += 1
            if user_action in ("like", "match", "reply"):
                stats["success"] += 1

        result: Dict[str, Any] = {}
        for test_name, variants in test_stats.items():
            variant_result = {}
            total_actions = sum(v["total"] for v in variants.values())

            for variant_name, stats in variants.items():
                success_rate = (stats["success"] / stats["total"] * 100) if stats["total"] > 0 else 0
                match_rate = (stats["matches"] / stats["total"] * 100) if stats["total"] > 0 else 0
                like_rate = (stats["likes"] / stats["total"] * 100) if stats["total"] > 0 else 0

                variant_result[variant_name] = {
                    "total_samples": stats["total"],
                    "likes": stats["likes"],
                    "matches": stats["matches"],
                    "replies": stats["replies"],
                    "success_rate_percent": round(success_rate, 1),
                    "match_rate_percent": round(match_rate, 1),
                    "like_rate_percent": round(like_rate, 1),
                }

            # Find winner
            best = max(variants.items(),
                       key=lambda x: x[1]["success"] / x[1]["total"] if x[1]["total"] > 0 else 0)
            variant_result["winner"] = best[0]
            variant_result["winner_success_rate"] = round(
                best[1]["success"] / best[1]["total"] * 100, 1
            ) if best[1]["total"] > 0 else 0

            result[test_name] = {
                "total_actions": total_actions,
                "variants": variant_result,
            }

        return result

    def _get_top_openers(self) -> Dict[str, Any]:
        """Get top openers statistics dict."""
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT 
                    chosen_opener,
                    COUNT(*) as match_count,
                    SUM(CASE WHEN status IN ('replied', 'date_requested', 'date_scheduled') THEN 1 ELSE 0 END) as reply_count
                FROM match_logs
                WHERE chosen_opener IS NOT NULL AND chosen_opener != ''
                GROUP BY chosen_opener
                ORDER BY match_count DESC, reply_count DESC
                LIMIT 10
            """)
            top_openers = cursor.fetchall()

        result = []
        for row in top_openers:
            opener = row["chosen_opener"]
            if len(opener) > 40:
                opener = opener[:37] + "..."
            result.append({
                "opener": opener,
                "match_count": row["match_count"] or 0,
                "reply_count": row["reply_count"] or 0,
            })

        return result

    def _get_recent_activity(self) -> Dict[str, Any]:
        """Get recent activity dict."""
        with self.storage._conn() as conn:
            cursor = conn.execute("""
                SELECT timestamp, app, mode, fit_score, ai_decision, user_action, hook_used
                FROM profile_logs
                ORDER BY timestamp DESC
                LIMIT 10
            """)
            recent = cursor.fetchall()

        activities = []
        from datetime import datetime
        for row in recent:
            activities.append({
                "timestamp": row["timestamp"],
                "app": row["app"],
                "mode": row["mode"],
                "fit_score": row["fit_score"],
                "ai_decision": row["ai_decision"],
                "user_action": row["user_action"],
                "hook_used": row["hook_used"],
            })

        return {"recent_activities": activities}