"""政策测试：静态扫描源码，确保没有进程级操作。

产品硬约束——阻断只作用于「请求」，绝不挂起或终止 Claude Code 进程。
这条不能靠人记，必须由 CI 守住。

扫描前会把注释与字符串整体涂空（保留换行），
否则本文件自己的黑名单、以及文档里"禁止 xxx"的说明都会被误判。
"""
from __future__ import annotations

import re
import unittest
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "pyladon_guard"

FORBIDDEN = [
    (r"\.kill\s*\(", "psutil.Process.kill"),
    (r"\.terminate\s*\(", "psutil.Process.terminate"),
    (r"\bTerminateProcess\b", "Win32 TerminateProcess"),
    (r"\bNtSuspendProcess\b", "NtSuspendProcess"),
    (r"\bNtResumeProcess\b", "NtResumeProcess"),
    (r"\btaskkill\b", "taskkill"),
    (r"\bsuspend\b", "suspend（挂起进程）"),
    (r"\bsend_signal\b", "send_signal"),
]


def _mask_literals(text: str) -> str:
    """把文档字符串、普通字符串、注释替换为空格，保留换行与行号。"""
    def blank(m: re.Match) -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    text = re.sub(r'"""(?:.|\n)*?"""', blank, text)
    text = re.sub(r"'''(?:.|\n)*?'''", blank, text)
    text = re.sub(r'"(?:[^"\\\n]|\\.)*"', blank, text)
    text = re.sub(r"'(?:[^'\\\n]|\\.)*'", blank, text)
    text = re.sub(r"#[^\n]*", blank, text)
    return text


class TestNoProcessTermination(unittest.TestCase):
    def test_source_has_no_process_control(self):
        hits: list[str] = []
        files = sorted(SRC.rglob("*.py"))   # 含 platform/ 子包
        self.assertTrue(files, "没找到源码，检查路径")

        for f in files:
            code = _mask_literals(f.read_text(encoding="utf-8"))
            for pat, label in FORBIDDEN:
                for m in re.finditer(pat, code, re.IGNORECASE):
                    line = code.count("\n", 0, m.start()) + 1
                    hits.append(f"{f.name}:{line} → {label}")

        self.assertEqual(hits, [], "阻断逻辑中出现了进程级操作：" + "；".join(hits))

    def test_masking_still_sees_real_calls(self):
        """反向自检：涂空逻辑不能把真实调用也吃掉。"""
        sample = (
            '"""文档里提到 NtSuspendProcess 不算"""\n'
            "# 注释里的 taskkill 也不算\n"
            "proc.kill()\n"
        )
        masked = _mask_literals(sample)
        self.assertNotIn("NtSuspendProcess", masked)
        self.assertNotIn("taskkill", masked)
        self.assertIn(".kill(", masked)

    def test_windows_impl_only_uses_settcpentry(self):
        text = (SRC / "platform" / "windows.py").read_text(encoding="utf-8")
        self.assertIn("SetTcpEntry", text)
        self.assertIn("MIB_TCP_STATE_DELETE_TCB", text)

    def test_macos_does_not_pretend_to_kill(self):
        """macOS 没有等价 API，必须老实说不行，而不是偷偷用 pfctl/杀进程。"""
        text = (SRC / "platform" / "macos.py").read_text(encoding="utf-8")
        self.assertIn("def can_kill", text)
        self.assertIn("return False", text)

    def test_kill_is_connection_level(self):
        text = (SRC / "guard.py").read_text(encoding="utf-8")
        self.assertIn("def _kill(self, pid: int, local: str, remote: str", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
