import json
import unittest

import agent
import legacy_admin as admin


class TestAgent(unittest.TestCase):
    def setUp(self):
        admin.reset()

    def test_dry_run_changes_nothing(self):
        before = admin.read_all()
        agent.build_plan(["Northville"], ["Economy"], "per_km", 10)
        self.assertEqual(before, admin.read_all())

    def test_guardrail_blocks_big_change(self):
        plan = agent.build_plan(["Northville"], ["Economy"], "per_km", 50)
        self.assertTrue(plan["errors"])

    def test_unknown_city_blocked(self):
        plan = agent.build_plan(["Atlantis"], ["Economy"], "per_km", 5)
        self.assertTrue(plan["errors"])

    def test_apply_then_rollback_restores(self):
        before = admin.read_all()
        plan = agent.build_plan(["Northville", "Southport"], ["Economy"], "per_km", 10)
        agent.PLANS.mkdir(exist_ok=True)
        path = agent.PLANS / f"{plan['id']}.json"
        path.write_text(json.dumps(plan))
        agent.apply(path, yes=True)
        self.assertEqual(admin.get_field("Northville", "Economy", "per_km"), 1.32)
        agent.rollback(plan["id"])
        self.assertEqual(before, admin.read_all())


if __name__ == "__main__":
    unittest.main()
