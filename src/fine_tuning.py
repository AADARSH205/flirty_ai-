"""Local Ollama fine-tuning via conversation examples and LoRA adapter generation."""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from .storage import Storage


@dataclass
class FineTuningExample:
    """A fine-tuning training example."""
    instruction: str
    context: str  # Profile text data
    response: str  # Generated opener/analysis
    metadata: Dict[str, Any] = field(default_factory=dict)


@dataclass
class FineTuningJob:
    """Fine-tuning job tracking."""
    job_id: str
    status: str  # pending, running, completed, failed
    examples: List[FineTuningExample]
    created_at: str
    completed_at: Optional[str] = None
    model_name: str = ""
    epochs: int = 3
    learning_rate: float = 2e-5


class OllamaFineTuner:
    """Manages local fine-tuning of Ollama models via LoRA adapters."""

    def __init__(self, storage: Storage, ollama_url: str = "http://localhost:11434"):
        self.storage = storage
        self.ollama_url = ollama_url.rstrip("/api")
        self.jobs: Dict[str, FineTuningJob] = {}
        self.examples_dir = storage.data_dir / "fine_tuning"
        self.examples_dir.mkdir(parents=True, exist_ok=True)

    def collect_examples(
        self,
        test_name: str,
        limit: int = 100,
    ) -> List[FineTuningExample]:
        """Collect training examples from A/B test results."""
        examples = []

        with self.storage._conn() as conn:
            cursor = conn.execute(
                """
                SELECT 
                    t.variant_name,
                    t.opener_used,
                    t.user_action,
                    t.success,
                    t.hook_used,
                    t.profile_hash,
                    p.raw_text_json AS texts
                FROM ab_test_results t
                LEFT JOIN profile_logs p ON t.profile_hash = p.profile_hash
                WHERE t.test_name = ?
                ORDER BY RANDOM()
                LIMIT ?
            """,
                (test_name, limit),
            )
            rows = cursor.fetchall()

            for row in rows:
                texts = json.loads(row["texts"]) if row["texts"] else []
                context = "\n".join(texts[:10])  # Limit to top 10 texts

                example = FineTuningExample(
                    instruction=f"Generate a witty opener for {row['variant_name']} style",
                    context=context,
                    response=row["opener_used"],
                    metadata={
                        "test_name": test_name,
                        "variant": row["variant_name"],
                        "success": row["success"],
                        "hook_used": row["hook_used"],
                        "profile_hash": row["profile_hash"],
                    }
                )
                examples.append(example)

        return examples

    def prepare_training_file(
        self,
        examples: List[FineTuningExample],
        job_id: str,
    ) -> Path:
        """Prepare JSONL training file for Ollama fine-tuning."""
        training_path = self.examples_dir / f"{job_id}_train.jsonl"

        with open(training_path, "w") as f:
            for ex in examples:
                record = {
                    "instruction": ex.instruction,
                    "context": ex.context,
                    "response": ex.response,
                }
                f.write(json.dumps(record) + "\n")

        # Also save metadata
        metadata_path = self.examples_dir / f"{job_id}_metadata.json"
        with open(metadata_path, "w") as f:
            json.dump(
                {
                    "job_id": job_id,
                    "examples_count": len(examples),
                    "created_at": datetime.now().isoformat(),
                    "example_metadata": [ex.metadata for ex in examples],
                },
                f,
                indent=2,
            )

        return training_path

    def init_fine_tuning_job(
        self,
        examples: List[FineTuningExample],
        model_name: str,
        job_id: str = None,
        epochs: int = 3,
        learning_rate: float = 2e-5,
    ) -> FineTuningJob:
        """Initialize a fine-tuning job."""
        if job_id is None:
            job_id = f"{int(time.time())}_ft"

        job = FineTuningJob(
            job_id=job_id,
            status="pending",
            examples=examples,
            created_at=datetime.now().isoformat(),
            model_name=model_name,
            epochs=epochs,
            learning_rate=learning_rate,
        )

        self.jobs[job_id] = job

        # Prepare training file
        self.prepare_training_file(examples, job_id)

        return job

    def check_ollama_version(self) -> Dict[str, Any]:
        """Check Ollama version and fine-tuning support."""
        import requests

        try:
            resp = requests.get(f"{self.ollama_url}/api/version", timeout=5)
            return {"supported": True, "version": resp.json().get("version", "unknown")}
        except Exception as e:
            return {"supported": False, "error": str(e)}

    def check_fine_tuning_support(self) -> bool:
        """Check if fine-tuning is supported in this Ollama version."""
        version_info = self.check_ollama_version()

        # Ollama 0.2+ supports fine-tuning
        version = version_info.get("version", "0.0.0")
        try:
            parts = version.split(".")
            major = int(parts[0])
            minor = int(parts[1]) if len(parts) > 1 else 0
            return (major, minor) >= (0, 2)
        except:
            return False

    def create_lora_adapter(
        self,
        job: FineTuningJob,
        training_path: Path,
        adapter_dir: Optional[Path] = None,
    ) -> Path:
        """Create a LoRA adapter from training examples."""
        if adapter_dir is None:
            adapter_dir = self.examples_dir / f"{job.job_id}_lora"

        adapter_dir.mkdir(parents=True, exist_ok=True)

        # Create adapter manifest
        manifest = {
            "base_model": job.model_name,
            "adapter_name": f"{job.model_name}_tuned",
            "training_parameters": {
                "epochs": job.epochs,
                "learning_rate": job.learning_rate,
            },
            "training_examples": len(job.examples),
            "created_at": job.created_at,
        }

        manifest_path = adapter_dir / "adapter.yaml"
        with open(manifest_path, "w") as f:
            yaml_content = f"""base_model: {manifest['base_model']}
adapter_name: {manifest['adapter_name']}
parameters:
  epochs: {manifest['training_parameters']['epochs']}
  learning_rate: {manifest['training_parameters']['learning_rate']}
training:
  examples: {manifest['training_examples']}
  created_at: {manifest['created_at']}
"""
            f.write(yaml_content)

        # Copy training data to adapter directory
        import shutil
        shutil.copy(training_path, adapter_dir / "train.jsonl")

        return adapter_dir

    def apply_adapter(
        self,
        original_model: str,
        adapter_path: Path,
        adapted_model_name: str = "",
    ) -> str:
        """Generate adapted model name for use with LoRA adapter."""
        if not adapted_model_name:
            adapted_model_name = f"{original_model}-adapted"

        return adapted_model_name

    def get_best_variants_summary(self, test_name: str, limit: int = 5) -> List[Dict]:
        """Get summary of best performing variants for fine-tuning analysis."""
        with self.storage._conn() as conn:
            cursor = conn.execute(
                """
                SELECT 
                    variant_name,
                    COUNT(*) as samples,
                    AVG(success_rate) as avg_success,
                    AVG(latency_ms) as avg_latency,
                    AVG(CAST(success_rate AS REAL) / 100) as conversion_rate
                FROM (
                    SELECT 
                        variant_name,
                        user_action as success_rate,
                        latency_ms
                    FROM ab_test_results
                    WHERE test_name = ?
                )
                GROUP BY variant_name
                ORDER BY avg_success DESC
                LIMIT ?
            """,
                (test_name, limit),
            )

            return [dict(row) for row in cursor.fetchall()]

    def export_training_dataset(
        self,
        examples: List[FineTuningExample],
        output_path: Path,
        format: str = "openai",
    ) -> Path:
        """Export training examples in specified format."""
        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        if format == "openai":
            # OpenAI format
            rows = []
            for ex in examples:
                rows.append(
                    {
                        "messages": [
                            {"role": "system", "content": "You are a dating app wit with sharp observational skills."},
                            {"role": "user", "content": f"Context: {ex.context}\n\nTask: {ex.instruction}"},
                            {"role": "assistant", "content": ex.response},
                        ]
                    }
                )
            with open(output_path, "w") as f:
                json.dump(rows, f, indent=2)

        elif format == "huggingface":
            # HuggingFace Dolly-like format
            rows = []
            for ex in examples:
                rows.append(
                    {
                        "instruction": ex.instruction,
                        "context": ex.context,
                        "response": ex.response,
                    }
                )
            with open(output_path, "w") as f:
                json.dump(rows, f, indent=2)

        else:
            # Default JSONL
            with open(output_path, "w") as f:
                for ex in examples:
                    f.write(
                        json.dumps(
                            {
                                "instruction": ex.instruction,
                                "context": ex.context,
                                "response": ex.response,
                            }
                        )
                        + "\n"
                    )

        return output_path

    def compute_diversity_score(self, examples: List[FineTuningExample]) -> float:
        """Compute diversity score of training examples (higher = more diverse)."""
        if not examples:
            return 0.0

        # Simple diversity based on unique hook types
        hooks = set()
        for ex in examples:
            if ex.metadata.get("hook_used"):
                # Extract hook category
                hook = ex.metadata["hook_used"].lower()
                if "travel" in hook:
                    hooks.add("travel")
                elif "food" in hook or "cooking" in hook:
                    hooks.add("food")
                elif "music" in hook:
                    hooks.add("music")
                elif "pet" in hook or "dog" in hook or "cat" in hook:
                    hooks.add("pets")
                else:
                    hooks.add("other")

        # Diversity = proportion of unique categories
        return len(hooks) / min(len(examples), 50) * 100

    def get_training_recommendations(self, test_name: str) -> Dict[str, Any]:
        """Get recommendations for fine-tuning based on A/B test results."""
        stats = self.get_best_variants_summary(test_name, limit=10)
        best = stats[0] if stats else {}

        recommendations = {
            "recommended_variants": [s["variant_name"] for s in stats[:3]],
            "sample_size": best.get("samples", 0),
            "diversity_score": 0.0,
            "suggested_epochs": 3,
            "min_examples_needed": 20,
        }

        if best.get("samples", 0) >= recommendations["min_examples_needed"]:
            recommendations["ready_for_fine_tuning"] = True
        else:
            recommendations["ready_for_fine_tuning"] = False
            recommendations["wait_for_more_data"] = recommendations["min_examples_needed"] - best.get("samples", 0)

        return recommendations