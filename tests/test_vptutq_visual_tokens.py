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

    def test_open_state_animations_stop_by_five_seconds(self):
        for name, css in (("vpt-vote-ping", THEME), ("vpt-timeline-ring", THEME), ("vpt-conference-ring", CONFERENCE), ("vpt-fallback-ring", EVENTS)):
            with self.subTest(animation=name):
                declaration = re.search(r"animation:\s*" + name + r"\s+([^;}]+)", css)
                self.assertIsNotNone(declaration)
                shorthand = declaration[1].strip()
                self.assertNotIn("infinite", shorthand)
                # Status indicators use duration, easing and an optional repetition count.
                duration = re.match(r"([\d.]+)s\s+", shorthand)
                self.assertIsNotNone(duration)
                repeats = re.search(r"\s(\d+)\s*$", shorthand)
                self.assertLessEqual(float(duration[1]) * (int(repeats[1]) if repeats else 1), 5)
