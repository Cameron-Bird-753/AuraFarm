"""Make a received line safe to keep: one line, no control characters, no obvious secret.

See ``docs/architecture/logs-spec.md`` section 5. The text comes from the network, so every
pattern here runs in linear time: names and values are matched possessively (``++``), and no
pattern can start again inside a word that it already went through.
"""

from __future__ import annotations

import re
from collections.abc import Callable

#: Longest text that is stored, in characters.
MAX_TEXT = 2000
#: Longest program or host name that is stored.
MAX_NAME = 100
REDACTED = "[redacted]"
CUT = "[cut]"

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]{0,20}[A-Za-z]")
#: Control characters, and invisible ones that reorder or hide text.
_CONTROL_RE = re.compile(
    "[\x00-\x1f\x7f-\x9f\u00ad\u061c\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff\ufff9-\ufffb"
    "\ud800-\udfff]"
)
_SPACES = frozenset("\t\n\v\f\r\x85\u2028\u2029")

#: Parts of a name whose value is a secret, wherever they are in the name.
_SECRET_WORDS = (
    "password|passwd|pwd|passphrase|secret|token|api[_.-]?key|access[_.-]?key|private[_.-]?key|"
    "auth[_.-]?key|credential|cookie|session[_.-]?id|signature|authsig|authorization"
)
_SECRET_NAME_RE = re.compile(rf"{_SECRET_WORDS}|(?:^|[_.-])pass$", re.IGNORECASE)
_SECRET_END_RE = re.compile(rf"(?:{_SECRET_WORDS}|(?:^|[_.-])pass)s?$", re.IGNORECASE)
#: A name, then ``=``, ``:`` or ``=>`` (also after a closing quote), or only a space.
_NAME_RE = re.compile(r"""(?<![\w.-])([\w.-]++)(\\?["']?\s{0,4}(?:=>|[=:])\s{0,4}|\s++)""")
_QUOTED_RE = re.compile(
    r"""\\"[^"]*+"?|\\'[^']*+'?|"(?:[^"\\]|\\.)*+(?:"|\\?$)|'(?:[^'\\]|\\.)*+(?:'|\\?$)"""
)
_VALUE_RE = re.compile(
    r"""(?:(?:bearer|basic|token|apikey|negotiate|ntlm)\s++)?[^\s&"']++""", re.IGNORECASE
)
_REST_RE = re.compile(r".++")
#: Schemes with one value after them; any other (Digest, AWS4) has many, up to the end.
_ONE_VALUE_RE = re.compile(r"(?:(?:bearer|basic|token|apikey|negotiate|ntlm)\s|\S++$)", re.I)

_BEARER_RE = re.compile(
    r"(?<![\w-])(bearer\s{1,4})(?=[^\s\"']*\d|[^\s\"']{16})[^\s\"',;]++", re.IGNORECASE
)
_USERINFO_RE = re.compile(r"(?<=://)[^\s/?#\"']++")
_KNOWN_TOKENS_RE = re.compile(
    r"(?<![\w-])(?:eyJ[\w-]{5,}+\.[\w-]++(?:\.[\w-]*+)?|gh[pousr]_\w{20,}+|github_pat_\w{20,}+|"
    r"glpat-[\w-]{15,}+|xox[a-z]-[\w-]{10,}+|(?:AKIA|ASIA)[0-9A-Z]{16}(?!\w))"
)
_KEY_BLOCK_RE = re.compile(r"-----BEGIN [A-Z ]{0,40}PRIVATE KEY-----")
_KEY_BLOCK_END_RE = re.compile(r"-----END [A-Z ]{0,40}PRIVATE KEY-----")


def one_line(text: str) -> str:
    """``text`` without terminal codes and control characters; line breaks become spaces."""
    text = _ANSI_RE.sub("", text)
    return _CONTROL_RE.sub(lambda match: " " if match[0] in _SPACES else "", text).strip()


def is_secret_name(name: str) -> bool:
    """Whether ``name: value`` at the start of a message is a secret and not a program name.

    Only the end counts here: ``db_password`` is one, ``token-service`` is a program.
    """
    return _SECRET_END_RE.search(name) is not None


def _value_end(text: str, name: str, start: int) -> int:
    """Where the secret value that begins at ``start`` ends."""
    quoted = _QUOTED_RE.match(text, start)
    if quoted is not None:
        return quoted.end()
    lowered = name.lower()
    whole = lowered.endswith("cookie") or (
        "authorization" in lowered and _ONE_VALUE_RE.match(text, start) is None
    )
    value = (_REST_RE if whole else _VALUE_RE).match(text, start)
    return start if value is None else value.end()


def _hide_named(text: str) -> str:
    """Hide the value after every name that says it is a secret."""
    parts: list[str] = []
    done = 0
    for match in _NAME_RE.finditer(text):
        name, separator = match.groups()
        if match.start() < done or _SECRET_NAME_RE.search(name) is None:
            continue
        # "password changed" is a sentence, "--password x" is not.
        if separator.isspace() and not name.startswith("-"):
            continue
        end = _value_end(text, name, match.end())
        if end > match.end():
            parts += (text[done : match.end()], REDACTED)
            done = end
    return "".join(parts) + text[done:] if parts else text


def _hide_userinfo(match: re.Match[str]) -> str:
    _, at, host = match[0].rpartition("@")
    return f"{REDACTED}@{host}" if at else match[0]


def _hide_key_blocks(text: str) -> str:
    parts: list[str] = []
    done = 0
    while (begin := _KEY_BLOCK_RE.search(text, done)) is not None:
        parts += (text[done : begin.start()], REDACTED)
        end = _KEY_BLOCK_END_RE.search(text, begin.end())
        done = len(text) if end is None else end.end()
    return "".join(parts) + text[done:]


def hide_secrets(text: str) -> str:
    """``text`` with the obvious secrets replaced by :data:`REDACTED`."""
    if "-----BEGIN " in text:
        text = _hide_key_blocks(text)
    if "://" in text:
        text = _USERINFO_RE.sub(_hide_userinfo, text)
    text = _hide_named(text)
    text = _BEARER_RE.sub(rf"\1{REDACTED}", text)
    return _KNOWN_TOKENS_RE.sub(REDACTED, text)


def clean_text(text: str, redact: Callable[[str], str], *, cut: bool = False) -> tuple[str, bool]:
    """The text to store, and whether something is missing at its end.

    ``redact`` hides the values that the hub knows. ``cut`` says that the end was already
    lost: the last word may then be half a secret that no pattern knows, so it goes too.
    """
    text = one_line(text)
    if cut:
        head, space, _ = text.rpartition(" ")
        text = head if space else ""
    text = hide_secrets(redact(text))
    if len(text) > MAX_TEXT:
        text, cut = text[:MAX_TEXT], True
    return (f"{text} {CUT}".lstrip() if cut else text), cut


def clean_name(text: str | None, redact: Callable[[str], str]) -> str | None:
    """A program or host name to store, or ``None`` when nothing is left of it."""
    if text is None:
        return None
    return hide_secrets(redact(one_line(text)))[:MAX_NAME] or None
