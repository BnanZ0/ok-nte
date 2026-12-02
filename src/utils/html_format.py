"""Helpers for formatting task instructions as HTML fragments."""


def join(*parts: str) -> str:
    """Concatenate HTML fragments into one string."""
    return "".join(parts)


def line(
    text: str,
    color: str = "",
    *,
    bold: bool = False,
    indent: int = 0,
    inline: bool = False,
    item: bool = False,
) -> str:
    """Format a list item, inline span, or paragraph, in order of precedence.

    Use list items inside <ol> or <ul>. Indentation applies to paragraphs.
    """
    if item:
        tag = "li"
    elif inline:
        tag = "span"
    else:
        tag = "p"

    styles = []
    if tag == "p":
        styles.append("margin: 0")
        if indent:
            styles.append(f"margin-left: {indent * 16}px")
    if color:
        styles.append(f"color: {color}")
    style = f' style="{"; ".join(styles)};"' if styles else ""
    content = f"<strong>{text}</strong>" if bold else text
    return f"<{tag}{style}>{content}</{tag}>"


def inline(text: str, color: str = "", *, bold: bool = False) -> str:
    """Format a fragment within a line."""
    return line(text, color, bold=bold, inline=True)


def ol(*items: str) -> str:
    """Format a compact ordered list, preserving markup within each item."""
    content = "".join(line(item, item=True) for item in items)
    return f'<ol style="margin: 0; margin-left: -12px;">{content}</ol>'


def gap(height: int = 8) -> str:
    """Format a spacer between task instruction paragraphs."""
    return f'<p style="margin: {height}px 0 0 0; font-size: 1px; line-height: 1px;">&nbsp;</p>'
