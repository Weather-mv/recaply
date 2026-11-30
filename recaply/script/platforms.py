"""
What each platform and format needs from a script: length, frame, where text is safe, how long the
hook has, how much of the caption shows before "more", and the rules that decide whether people stay.

Formats:
  short     vertical video, one idea, 15-60 s (TikTok, Reels, Shorts, Facebook Reels, Spotlight)
  video     a square / landscape feed video (LinkedIn, X)
  long      a long YouTube video: a cold open, then chapters
  carousel  swipe slides (Instagram, LinkedIn document posts)
  text      a written post or thread (X thread, LinkedIn post, Facebook post)

Lengths are seconds for video, slides for carousels and posts / paragraphs for text.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field

FORMATS = ("short", "video", "long", "carousel", "text")


@dataclass(frozen=True)
class Platform:
    key: str
    label: str
    network: str                      # icon / brand family: tiktok, instagram, youtube, facebook, linkedin, x, snapchat
    format: str
    aspect: str = "9:16"
    size: str = "1080x1920"
    length: tuple[int, int, int] = (15, 60, 30)        # low, high, default
    hook_window: float = 3.0          # seconds the hook has before the viewer decides
    max_beat: float = 4.0             # seconds on one beat before the frame has to change
    wpm: int = 165
    safe_zone: str = ""
    caption_max: int = 2200
    fold: int = 125                   # characters of the caption shown before "more"
    hashtags: tuple[int, int] = (3, 5)
    item_max: int = 0                 # characters per post (threads) or words per slide
    rules: tuple[str, ...] = field(default_factory=tuple)

    @property
    def unit(self) -> str:
        return {"carousel": "slides", "text": "posts" if self.item_max else "paragraphs"}.get(self.format, "seconds")

    @property
    def timed(self) -> bool:
        return self.format in ("short", "video", "long")

    def public(self) -> dict:
        d = asdict(self)
        d["unit"], d["timed"] = self.unit, self.timed
        return d


SHORT_RULES = (
    "One idea per video. If there are two, that's two videos.",
    "No intro, greeting or name. Start at the sentence you'd normally reach at second six.",
    "The hook is said AND shown: a spoken line and a separate on-screen line of six words or fewer, up at frame 1.",
    "Something moves in the first frame. A still talking head at 0:00 wastes the hook.",
    "Change the frame every beat (cut, zoom, b-roll, text, angle). A static shot is where people leave.",
    "Numbers over adjectives. If a number is needed and unknown, write {{your number}}; never invent one.",
    "Deliver what the hook promised before the halfway mark; end on one ask and echo a word from the hook so the loop lands.",
    "Burn in captions: most people watch muted first.",
)

PLATFORMS: dict[str, Platform] = {p.key: p for p in (
    Platform("tiktok", "TikTok", "tiktok", "short", length=(15, 60, 30), hook_window=2.5,
             safe_zone="Keep text inside the middle: clear of the top 150 px, the bottom 420 px (caption and sound) "
                       "and the right 140 px (buttons) of a 1080x1920 frame.",
             caption_max=4000, fold=90, hashtags=(3, 5),
             rules=SHORT_RULES + ("Native, lo-fi and fast beats polished. Talk like a person, not a brand.",
                                  "Trending sounds help reach but only when the idea doesn't need your voice.")),
    Platform("instagram_reel", "Instagram Reel", "instagram", "short", length=(15, 45, 30),
             safe_zone="Nothing above y=230 or below y=1440, and keep the right 230 px clear on 1080x1920.",
             caption_max=2200, fold=125, hashtags=(3, 5),
             rules=SHORT_RULES + ("Sends and saves count more than likes: give people a reason to send it to one friend.",)),
    Platform("youtube_short", "YouTube Short", "youtube", "short", length=(15, 60, 35),
             safe_zone="Keep text clear of the bottom 380 px (title and channel) and the right 160 px of 1080x1920.",
             caption_max=5000, fold=100, hashtags=(2, 3),
             rules=SHORT_RULES + ("A title of at most 60 characters that makes a promise; the loop matters most here, "
                                  "because replays count as views.",)),
    Platform("facebook_reel", "Facebook Reel", "facebook", "short", length=(15, 60, 30),
             safe_zone="Keep text clear of the bottom 35% and the right 120 px.",
             caption_max=2200, fold=125, hashtags=(2, 4),
             rules=SHORT_RULES + ("The audience skews older and watches with sound more often: the spoken line carries more.",)),
    Platform("snapchat_spotlight", "Snapchat Spotlight", "snapchat", "short", length=(10, 60, 25), hook_window=2.0,
             safe_zone="Keep text clear of the top 200 px and the bottom 340 px.",
             caption_max=160, fold=160, hashtags=(1, 3),
             rules=SHORT_RULES + ("Shorter wins: aim for under 30 seconds and a payoff before 15.",)),
    Platform("linkedin_video", "LinkedIn video", "linkedin", "video", aspect="4:5", size="1080x1350",
             length=(30, 120, 60), hook_window=3.0, max_beat=6.0, wpm=155,
             safe_zone="Burnt-in captions sit in the lower third; keep the hook text in the top half.",
             caption_max=3000, fold=210, hashtags=(2, 3),
             rules=("Professional, not corporate: one lesson or story from real work, told plainly.",
                    "Open on the result or the mistake, not on who you are.",
                    "Most people watch muted at work: captions burnt in, and the on-screen text carries the idea.",
                    "End with a question people can answer from their own experience.",
                    "Numbers over adjectives; never invent a client, number or result.")),
    Platform("x_video", "X video", "x", "video", aspect="16:9", size="1920x1080", length=(15, 90, 40), hook_window=2.5,
             max_beat=5.0, caption_max=280, fold=280, hashtags=(0, 2),
             rules=("The post text above the video is the real hook: one sharp line under 200 characters.",
                    "Autoplay is muted: the first frame needs text that makes the claim.",
                    "Strong opinions travel; say the thing other people in the niche won't.",
                    "Never invent facts or numbers.")),
    Platform("youtube_video", "YouTube video", "youtube", "long", aspect="16:9", size="1920x1080",
             length=(180, 1200, 480), hook_window=15.0, max_beat=45.0, wpm=155,
             safe_zone="Keep text away from the bottom 15% (player controls) and top-right corner (cards).",
             caption_max=5000, fold=150, hashtags=(2, 3),
             rules=("The first 15 seconds confirm the title and thumbnail's promise and show what's coming; no channel intro.",
                    "Cold open: show the most interesting moment or result first, then go back to explain.",
                    "Split it into chapters of 1-3 minutes; each chapter opens with a reason to keep watching (an open loop).",
                    "Re-hook around the 30% mark, where viewers drop off most.",
                    "Pattern interrupts every 20-40 s: b-roll, graphics, a new angle, a zoom, sound.",
                    "One call to action, after the payoff, not before it.",
                    "Never invent facts, numbers or results.")),
    Platform("instagram_carousel", "Instagram carousel", "instagram", "carousel", aspect="4:5", size="1080x1350",
             length=(5, 10, 8), caption_max=2200, fold=125, hashtags=(3, 5), item_max=25,
             safe_zone="Keep cover text clear of the outer 120 px on every side so the grid crop never cuts it.",
             rules=("Slide 1 is the cover: six words or fewer, big, a promise. It decides 80% of the result.",
                    "Slide 2 is a second cover (Instagram re-shows carousels from slide 2): it must stand on its own.",
                    "One idea per slide: a 3-7 word headline and at most 25 words under it.",
                    "A recap slide near the end that works as a screenshot people send.",
                    "The last slide has one ask: save, comment a keyword, or follow. Number the slides (3/8).")),
    Platform("linkedin_carousel", "LinkedIn carousel (PDF)", "linkedin", "carousel", aspect="4:5", size="1080x1350",
             length=(6, 12, 9), caption_max=3000, fold=210, hashtags=(2, 3), item_max=30,
             rules=("The cover names a specific outcome for a specific reader.",
                    "One step or idea per slide; a framework with parts works best.",
                    "A summary slide, then one ask. Big text: most people read it on a phone.")),
    Platform("x_thread", "X thread", "x", "text", length=(4, 12, 7), caption_max=280, fold=280, hashtags=(0, 1),
             item_max=280,
             rules=("Post 1 is the whole hook: a specific claim or result with a reason to open the thread.",
                    "Each post makes one point and stands alone if quoted.",
                    "Short lines, plain words; no 'A thread 🧵' and no numbering like '1/'.",
                    "The last post sums up and asks for one thing (follow, reply or repost the first post).")),
    Platform("linkedin_post", "LinkedIn post", "linkedin", "text", length=(4, 12, 7), caption_max=3000, fold=210,
             hashtags=(2, 3),
             rules=("The first two lines show before 'see more' (about 210 characters): they must make people click.",
                    "One line per paragraph, white space between; a story with a lesson beats a list of tips.",
                    "End with a question people can answer from their own work.",
                    "No 'I'm humbled to announce'; never invent a client, number or result.")),
    Platform("facebook_post", "Facebook post", "facebook", "text", length=(3, 8, 5), caption_max=63206, fold=480,
             hashtags=(0, 2),
             rules=("Lead with the story or the question, conversational, like talking to a friend.",
                    "Ask something people want to answer in the comments.")),
)}

GROUPS = (
    ("Short video", ("tiktok", "instagram_reel", "youtube_short", "facebook_reel", "snapchat_spotlight")),
    ("Feed video", ("linkedin_video", "x_video")),
    ("Long video", ("youtube_video",)),
    ("Carousel", ("instagram_carousel", "linkedin_carousel")),
    ("Text", ("x_thread", "linkedin_post", "facebook_post")),
)


def get(key: str) -> Platform | None:
    return PLATFORMS.get(str(key or ""))


def clamp_length(p: Platform, value) -> int:
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        return p.length[2]
    return max(p.length[0], min(p.length[1], v))
