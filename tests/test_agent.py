import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from agent import handle_approval, handle_command, parse_command  # noqa: E402


class TestAgentDesk(unittest.TestCase):
    def test_open_hinglish(self):
        r = parse_command("YouTube kholo")
        self.assertEqual(r["tool"], "open_website")
        self.assertIn("youtube.com", r["url"])

    def test_open_english(self):
        r = parse_command("open github")
        self.assertIn("github.com", r["url"])

    def test_search_hinglish(self):
        r = parse_command("python jobs search karo")
        self.assertEqual(r["tool"], "search_web")
        self.assertIn("python+jobs", r["url"])

    def test_split_bill(self):
        r = parse_command("2400 ka bill 4 logo mein baanto")
        self.assertEqual(r["per_person"], 660.0)  # 2400 + 10% tip / 4

    def test_emi(self):
        r = parse_command("EMI 500000 par 10% 5 saal")
        self.assertEqual(r["tool"], "emi_calculator")
        self.assertAlmostEqual(r["emi"], 10623.52, delta=1)

    def test_days_until(self):
        r = parse_command("2099-01-01 tak kitne din")
        self.assertEqual(r["tool"], "days_until")
        self.assertGreater(r["days"], 0)

    def test_note_creates_file(self):
        r = parse_command("note banao: test note agentdesk")
        self.assertEqual(r["tool"], "create_note")
        path = Path(__file__).resolve().parent.parent / r["file"]
        self.assertTrue(path.exists())
        path.unlink()

    def test_sensitive_needs_approval_and_simulates(self):
        r = handle_command("email bhejo HR ko")
        self.assertTrue(r["needs_approval"])
        out = handle_approval(r["approval_id"], True)
        self.assertTrue(out["simulated"])

    def test_sensitive_rejected(self):
        r = handle_command("file delete karo")
        out = handle_approval(r["approval_id"], False)
        self.assertFalse(out["approved"])

    def test_help(self):
        self.assertEqual(parse_command("help")["tool"], "help")


if __name__ == "__main__":
    unittest.main()


class TestMemoryAndBrain(unittest.TestCase):
    def setUp(self):
        import os, tempfile
        self.tmp = tempfile.mkdtemp()
        os.environ["AGENTDESK_MEMORY_FILE"] = f"{self.tmp}/memory.json"
        os.environ["AGENTDESK_NOTES_DIR"] = f"{self.tmp}/notes"

    def tearDown(self):
        import os
        os.environ.pop("AGENTDESK_MEMORY_FILE", None)
        os.environ.pop("AGENTDESK_NOTES_DIR", None)

    def test_remember_and_recall_persist(self):
        import agent
        self.assertEqual(agent.parse_command(
            "yaad rakho mera interview kal 11 baje hai")["tool"], "remember")
        r = agent.parse_command("kya yaad hai tumhe")
        self.assertEqual(r["tool"], "recall")
        self.assertIn("interview kal", r["reply"])
        # persisted on disk, survives reload
        self.assertEqual(agent.load_memory()["facts"][0]["text"],
                         "mera interview kal 11 baje hai")

    def test_todo_add_list_complete(self):
        import agent
        agent.parse_command("todo add karo resume bhejna hai")
        self.assertIn("resume bhejna", agent.parse_command("mere kaam dikhao")["reply"])
        agent.parse_command("todo 1 done karo")
        self.assertTrue(agent.load_memory()["todos"][0]["done"])

    def test_note_indexed_in_memory(self):
        import agent
        agent.parse_command("note banao: demo kal hai")
        self.assertIn("demo kal hai", agent.tool_recall()["reply"])

    def test_brain_chat_and_tool_via_mock(self):
        import agent, os
        os.environ.pop('AGENTDESK_BRAIN', None)
        orig = agent._nvidia_chat
        try:
            agent._nvidia_chat = lambda s, p: (
                '{"tool":"chat","arg":"","numbers":[],"reply":"Bhai, pehle portfolio live karo."}')
            r = agent.llm_brain("remote job kaise milegi bhai")
            self.assertEqual(r["tool"], "chat")
            self.assertIn("portfolio", r["reply"])
            agent._nvidia_chat = lambda s, p: (
                '{"tool":"add_todo","arg":"Composio prep","numbers":[],"reply":"add kar diya"}')
            r = agent.llm_brain("kal ke liye composio prep wala kaam jod do na")
            self.assertEqual(r["tool"], "add_todo")
            self.assertEqual(agent.load_memory()["todos"][-1]["text"], "Composio prep")
        finally:
            agent._nvidia_chat = orig

    def test_brain_failure_falls_back_to_rules(self):
        import agent, os
        orig = agent._nvidia_chat
        try:
            agent._nvidia_chat = lambda s, p: None
            os.environ.pop("LLM_API_KEY", None)
            r = agent.handle_command("kuch ajeeb sa sawal hai ye")
            self.assertEqual(r["tool"], "search_web")  # honest rule fallback
        finally:
            agent._nvidia_chat = orig
