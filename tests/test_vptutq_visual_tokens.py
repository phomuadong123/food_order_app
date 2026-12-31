"""Offline contrast and status-motion regression checks on VPTUTQ styles."""
import pathlib
import re
import unittest


CSS = pathlib.Path(__file__).resolve().parents[1] / "food_order_app" / "public" / "css"
THEME = (CSS / "vptutq_theme.css").read_text(encoding="utf-8")
CONFERENCE = (CSS / "conference.css").read_text(encoding="utf-8")
EVENTS = (CSS / "vptutq_events.css").read_text(encoding="utf-8")


def declarations(source, selector):
    body = re.search(re.escape(selector) + r"\s*\{([^{}]+)\}", source)
    if not body:
        raise AssertionError("Missing CSS rule: " + selector)
    return dict(tuple(part.strip() for part in declaration.split(":", 1))
                for declaration in body[1].split(";") if declaration.strip())


def luminance(color):
    channels = [int(color[i:i + 2], 16) / 255.0 for i in (1, 3, 5)]
    linear = [s / 12.92 if s <= 0.04045 else ((s + 0.055) / 1.055) ** 2.4 for s in channels]
    return sum(value * weight for value, weight in zip(linear, (0.2126, 0.7152, 0.0722)))


def contrast(a, b):
    darkest, lightest = sorted((luminance(a), luminance(b)))
    return (lightest + 0.05) / (darkest + 0.05)


class VisualTokenTests(unittest.TestCase):
    def test_small_vote_status_labels(self):
        for state in ("open", "closed", "upcoming"):
            with self.subTest(state=state):
                rule = declarations(THEME, f".vpt-session-badge.is-{state}")
                self.assertGreaterEqual(contrast(rule["color"], rule["background"]), 4.5)

    def test_event_and_soon_labels_contrast(self):
        for state in ("planned","soon","ongoing","ended"):
            rule=declarations(THEME,f'.vpt-timeline[data-phase="{state}"] .vpt-timeline-badge')
            self.assertGreaterEqual(contrast(rule["color"],rule["background"]),4.5)
        rule=declarations(THEME,".vpt-session-badge.is-upcoming.is-soon")
        self.assertGreaterEqual(contrast(rule["color"],rule["background"]),4.5)

    def test_input_edges_on_light_field_surface(self):
        rule = declarations(THEME, '.vpt-main :is(input:not([type="checkbox"]):not([type="radio"]), select, textarea)')
        self.assertGreaterEqual(contrast(rule["border-color"], "#ffffff"), 3.0)

    def test_open_state_pulses_continuously_only_without_reduced_motion(self):
        for name, css, selector in (
            ("vpt-vote-ping", THEME, ".vpt-session-badge.is-open i::after"),
            ("vpt-timeline-ring", THEME, '.vpt-timeline[data-phase="ongoing"] .vpt-timeline-dot::after'),
            ("vpt-conference-ring", CONFERENCE, '.vpt-conference .vpt-state[data-conference-state="open"]::before'),
            ("vpt-fallback-ring", EVENTS, '.vpt-events .ev-badge[data-tone="ongoing"]::before'),
        ):
            with self.subTest(animation=name):
                # Extract the actual motion-gated rule, not the ordinary
                # static base pseudo-element with the same selector.
                media_blocks = re.findall(r"@media\s*\(prefers-reduced-motion:\s*no-preference\)\s*\{([^{}]*(?:\{[^{}]*\}[^{}]*)*)\}", css)
                matching = [block for block in media_blocks if name in block]
                self.assertEqual(len(matching), 1)
                rule = declarations(matching[0], selector)
                self.assertRegex(rule["animation"], r"^" + name + r"\s+1s\s+.+\sinfinite$")
                self.assertEqual(len(re.findall(r"animation:\s*" + name + r"\b", css)), 1)
        self.assertEqual(declarations(THEME, ".vpt-session-badge i")["background"], "var(--badge-dot)")
        self.assertEqual(declarations(THEME, '.vpt-timeline[data-phase="ongoing"] .vpt-timeline-dot')["background"], "#dc2626")
        self.assertEqual(declarations(CONFERENCE, '.vpt-conference .vpt-state[data-conference-state="open"]::before')["background"], "#dc2626")
