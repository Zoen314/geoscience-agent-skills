"""Check the public monitoring example against the local state CLI."""

import importlib.util
import re
import shlex
import unittest
from pathlib import Path

SKILL_ROOT = Path(__file__).parents[1]


class SkillContractTests(unittest.TestCase):
    def test_documented_commands_parse_and_bind_a_thread_heartbeat(self):
        skill = (SKILL_ROOT / "SKILL.md").read_text(encoding="utf-8")
        script = SKILL_ROOT / "scripts" / "guardian_state.py"
        spec = importlib.util.spec_from_file_location("guardian_cli_contract", script)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        parser = module.build_parser()

        examples = {}
        for block in re.findall(r"```sh\n(.*?)\n```", skill, flags=re.DOTALL):
            for command in block.replace("\\\n", " ").splitlines():
                executable, path, *arguments = shlex.split(command)
                self.assertEqual((executable, path), ("python", "scripts/guardian_state.py"))
                parsed = parser.parse_args(arguments)
                examples[parsed.command] = parsed

        self.assertEqual(set(examples), {"find", "init", "set-automation", "observe"})
        registration = examples["init"]
        self.assertEqual(examples["find"].cluster, registration.cluster)
        self.assertEqual(examples["observe"].job_id, registration.job_id)
        binding = examples["set-automation"]
        self.assertEqual(binding.automation_kind, "heartbeat")
        self.assertEqual(binding.automation_destination, "thread")
        self.assertIn(f"INTERVAL={registration.interval_hours * 60}", skill)

    def test_recurring_prompt_covers_terminal_cleanup(self):
        prompt = (SKILL_ROOT / "references" / "automation-prompt.md").read_text(
            encoding="utf-8"
        )
        for term in ("{{STATE_FILE}}", "$slurm-job-guardian", "notification_pending",
                     "mark-notified", "PAUSED", "mark-paused"):
            with self.subTest(term=term):
                self.assertIn(term, prompt)


if __name__ == "__main__":
    unittest.main()
