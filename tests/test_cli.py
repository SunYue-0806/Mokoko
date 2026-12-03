# -*- coding: UTF-8 -*-
"""CLI 入口测试：参数解析、配置优先级、默认只读策略。

这些测试不发网络请求，也不会读真实的 ``~/.dsh``。
"""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mokoko import cli


class TestParseArgs(unittest.TestCase):
    def test_defaults(self):
        args = cli.parse_args([])
        self.assertFalse(args.debug)
        self.assertFalse(args.allow_write)
        self.assertEqual(args.workspace, ".")
        self.assertEqual(args.max_steps, cli.DEFAULT_MAX_STEPS)
        self.assertIsNone(args.model)
        self.assertIsNone(args.base_url)

    def test_overrides(self):
        args = cli.parse_args([
            "--debug", "--allow-write", "--max-steps", "3",
            "--workspace", "/tmp", "--model", "m", "--base-url", "http://x",
        ])
        self.assertTrue(args.debug)
        self.assertTrue(args.allow_write)
        self.assertEqual(args.max_steps, 3)
        self.assertEqual(args.workspace, "/tmp")
        self.assertEqual(args.model, "m")
        self.assertEqual(args.base_url, "http://x")


class TestResolveModelSettings(unittest.TestCase):
    def test_env_takes_precedence_over_defaults(self):
        env = {
            "DEEPSEEK_API_KEY": "sk-env",
            "DEEPSEEK_BASE_URL": "https://env.example/v1/",
            "DEEPSEEK_MODEL": "env-model",
        }
        with mock.patch.dict(os.environ, env, clear=True), \
                mock.patch.object(cli, "_read_dsh_refs", return_value={}):
            settings = cli.resolve_model_settings()

        self.assertEqual(settings["api_key"], "sk-env")
        self.assertEqual(settings["base_url"], "https://env.example/v1")  # 去掉尾部斜杠
        self.assertEqual(settings["model"], "env-model")

    def test_explicit_override_wins(self):
        with mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": "sk-env"}, clear=True), \
                mock.patch.object(cli, "_read_dsh_refs", return_value={}):
            settings = cli.resolve_model_settings("override-model", "https://override/v1")

        self.assertEqual(settings["model"], "override-model")
        self.assertEqual(settings["base_url"], "https://override/v1")

    def test_missing_key_raises(self):
        with mock.patch.dict(os.environ, {}, clear=True), \
                mock.patch.object(cli, "_read_dsh_refs", return_value={}):
            with self.assertRaises(RuntimeError) as ctx:
                cli.resolve_model_settings()

        self.assertIn("DEEPSEEK_API_KEY", str(ctx.exception))

    def test_reads_key_from_dsh_refs(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / ".dsh").mkdir()
            (home / ".dsh" / ".credentials.yaml").write_text(
                "refs:\n"
                "  DEEPSEEK_API_KEY: 'sk-dsh'\n"
                "  OTHER: plain\n"
                "providers:\n"
                "  foo: bar\n",
                encoding="utf-8",
            )
            with mock.patch.dict(os.environ, {}, clear=True), \
                    mock.patch("pathlib.Path.home", return_value=home):
                refs = cli._read_dsh_refs()
                settings = cli.resolve_model_settings()

        self.assertEqual(refs, {"DEEPSEEK_API_KEY": "sk-dsh", "OTHER": "plain"})
        self.assertEqual(settings["api_key"], "sk-dsh")


class TestBuildAgent(unittest.TestCase):
    SETTINGS = {"api_key": "sk-test", "base_url": "https://example/v1", "model": "m"}

    def test_default_is_read_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = cli.build_agent(self.SETTINGS, Path(tmp))
            names = {tool.card.name for tool in agent.tool_registry.list()}

        self.assertTrue({"read_file", "glob", "grep", "fetch_webpage"} <= names)
        self.assertFalse({"write_file", "edit_file", "bash"} & names)

    def test_allow_write_registers_dangerous_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            agent = cli.build_agent(self.SETTINGS, Path(tmp), allow_write=True)
            names = {tool.card.name for tool in agent.tool_registry.list()}

        self.assertTrue({"write_file", "edit_file", "bash"} <= names)


if __name__ == "__main__":
    unittest.main()
