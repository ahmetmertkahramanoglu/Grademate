"""Step 14 (part 1): remove student identity from code before it is sent to the AI.

Replaced with an anonymous id:
- the student's name, name parts, e-mail and any other roster terms (whole words, any case),
- every e-mail address,
- long numbers (8+ digits, e.g. student numbers) inside comments only, so number
  literals in the code itself are left alone.
"""

import io
import re
import tokenize
from collections.abc import Iterable

EMAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
LONG_NUMBER = re.compile(r"\b\d{8,}\b")


class Anonymizer:
    def anonymize(self, code: str, roster: Iterable[str] = (), anon_id: str = "STUDENT") -> str:
        text = EMAIL.sub(anon_id, code)

        terms = {term.strip() for term in roster if term and len(term.strip()) >= 3}
        for term in sorted(terms, key=len, reverse=True):  # longest first: full name before parts
            pattern = r"(?<!\w)" + re.escape(term) + r"(?!\w)"
            text = re.sub(pattern, anon_id, text, flags=re.IGNORECASE)

        return self._scrub_comment_numbers(text, anon_id)

    def _scrub_comment_numbers(self, code: str, anon_id: str) -> str:
        lines = code.splitlines(keepends=True)
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(code).readline))
        except (tokenize.TokenError, SyntaxError, IndentationError):
            # Broken code: fall back to treating everything after '#' as a comment
            return "".join(self._scrub_line(line, anon_id) for line in lines)

        for tok in reversed(tokens):  # right to left so column positions stay valid
            if tok.type == tokenize.COMMENT and LONG_NUMBER.search(tok.string):
                row, col = tok.start
                line = lines[row - 1]
                end_col = col + len(tok.string)
                lines[row - 1] = line[:col] + LONG_NUMBER.sub(anon_id, tok.string) + line[end_col:]
        return "".join(lines)

    @staticmethod
    def _scrub_line(line: str, anon_id: str) -> str:
        if "#" not in line:
            return line
        code_part, comment = line.split("#", 1)
        return code_part + "#" + LONG_NUMBER.sub(anon_id, comment)


def roster_for(display_name: str = "", email: str = "") -> list[str]:
    """Terms to hide for one student: full name, each name part and e-mail."""
    terms = [display_name, email]
    terms += display_name.split()
    if email:
        terms.append(email.split("@")[0])
    return [t for t in terms if t]
