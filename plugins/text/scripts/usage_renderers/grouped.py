"""The grouped /usage renderer. Input is the documented version 1 reading JSON."""
import datetime as dt
from collections import Counter
from pathlib import Path

INK, SUB, FAINT = '#111827', '#6b7280', '#9ca3af'
TRACK, LINE, BG, CARD = '#e5e7eb', '#e5e7eb', '#ffffff', '#f7f8fa'


def ordered(accounts):
    def rank(a):
        peak = max((w['percent'] for w in a['limits'] if w['percent'] is not None), default=-1)
        return (a['provider'] != 'claude', a['state'] != 'read', -peak, a['email'].casefold())
    return sorted(accounts, key=rank)


def colour(p):
    return FAINT if p is None else '#2e7d32' if p < 60 else '#ef6c00' if p < 85 else '#c62828'


def reset_words(limit, data):
    seconds = limit.get('resets_at')
    if seconds is None:
        return limit.get('note') or 'reset not stated'
    if seconds <= data['measured_at']:
        return 'reset due now'
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(data['timezone']) if data.get('timezone') else None
    moment = dt.datetime.fromtimestamp(seconds, tz).astimezone() if tz is None else dt.datetime.fromtimestamp(seconds, tz)
    clock = moment.strftime('%I:%M %p').lstrip('0')
    return 'resets ' + (moment.strftime('%a ') if seconds - data['measured_at'] >= 86400 else '') + clock


def unreadable_words(account):
    reason = account.get('reason') or 'reading unavailable'
    if 'organization' in reason:
        return 'Login organization changed or is unknown — sign in for /usage'
    if 'email' in reason:
        return 'Login email differs or is unknown — sign in for /usage'
    if 'expired' in reason:
        return 'Login expired — sign in for /usage'
    if 'sign in' in reason:
        return 'Sign-in required — run --sign-in'
    if 'sign-in' in reason and 'unreadable' in reason:
        return 'Login unreadable — sign in for /usage'
    if 'installed' in reason:
        return 'CLI missing — install ' + ('Claude Code' if account['provider'] == 'claude' else 'Codex')
    if 'HTTP' in reason:
        return reason + ' — retry later'
    if 'renew' in reason:
        return 'Login renewal failed — sign in for /usage'
    return reason + ' — check login and retry'


def render(data, output_path):
    from PIL import Image, ImageDraw, ImageFont
    if data.get('version') != 1:
        raise ValueError('unsupported usage JSON version')
    fonts = {}

    def font(size, bold=False):
        if (size, bold) not in fonts:
            names = (['/System/Library/Fonts/Supplemental/Arial Bold.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf'] if bold else
                     ['/System/Library/Fonts/Supplemental/Arial.ttf', '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf'])
            for name in names:
                if Path(name).is_file():
                    fonts[size, bold] = ImageFont.truetype(name, size)
                    break
            else:
                fonts[size, bold] = ImageFont.load_default()
        return fonts[size, bold]

    accounts = ordered(data['accounts'])
    counts = Counter((a['provider'], a['email'].casefold()) for a in accounts)
    probe = ImageDraw.Draw(Image.new('RGB', (1, 1)))
    def plan(a):
        words = str(a.get('plan') or 'Plan unknown').replace('default_claude_', '').replace('_', ' ').split()
        text = ' '.join(w.capitalize() if w.isalpha() else w for w in words)
        if counts[a['provider'], a['email'].casefold()] > 1:
            organization = a.get('organization') or f"Organization unknown (slot {a.get('slot', 1)})"
            text += ' · ' + organization
        return text
    # Grow for full emails, long model names and reasons; never mask or elide an account.
    width = max([1000] + [int(probe.textlength(a['email'], font=font(18, True)) + probe.textlength(plan(a), font=font(15)) + 120) for a in accounts])
    width = max([width] + [int(probe.textlength(unreadable_words(a), font=font(13))) + 92 for a in accounts if a['state'] != 'read'])
    label_width = max([174] + [int(probe.textlength(w['name'], font=font(14))) + 24 for a in accounts for w in a['limits']])
    bar_x = 46 + label_width
    width = max(width, bar_x + 780)
    heights = {id(a): (42 + 34 * len(a['limits']) if a['state'] == 'read' else 76) for a in accounts}
    groups = [p for p in ('claude', 'codex') if any(a['provider'] == p for a in accounts)]
    height = 90 + sum(heights.values()) + 16 * len(accounts) + 52 * len(groups) + 30
    image = Image.new('RGB', (width, height), BG)
    d = ImageDraw.Draw(image)
    d.text((28, 22), 'Usage', font=font(34, True), fill=INK)
    from zoneinfo import ZoneInfo
    tz = ZoneInfo(data['timezone']) if data.get('timezone') else None
    moment = dt.datetime.fromtimestamp(data['measured_at'], tz)
    d.text((148, 34), moment.strftime('%I:%M %p, %a %b %d').lstrip('0'), font=font(18), fill=SUB)
    y = 90
    for provider in groups:
        d.text((28, y), 'Claude' if provider == 'claude' else 'Codex', font=font(24, True), fill=INK)
        y += 40
        for a in (a for a in accounts if a['provider'] == provider):
            block = heights[id(a)]
            d.rounded_rectangle((28, y, width - 28, y + block), radius=12, fill=CARD, outline=LINE)
            d.text((46, y + 10), a['email'], font=font(18, True), fill=INK)
            text = plan(a)
            d.text((width - 46 - d.textlength(text, font=font(15)), y + 12), text, font=font(15), fill=SUB)
            yy = y + 42
            if a['state'] != 'read':
                text = unreadable_words(a)
                d.text((46, yy), text, font=font(13), fill=SUB)
            for limit in a['limits']:
                p = limit['percent']
                d.text((46, yy), limit['name'], font=font(14), fill=INK)
                d.rounded_rectangle((bar_x, yy + 3, bar_x + 440, yy + 13), radius=5, fill=TRACK)
                if p is not None and p > 0:
                    d.rounded_rectangle((bar_x, yy + 3, bar_x + max(10, 440 * min(p, 100) / 100), yy + 13), radius=5, fill=colour(p))
                d.text((bar_x + 456, yy - 2), '—' if p is None else f'{p:g}%', font=font(16, True), fill=colour(p))
                d.text((bar_x + 530, yy), reset_words(limit, data), font=font(13), fill=SUB)
                yy += 34
            y += block + 16
        y += 12
    d.text((28, y), 'green under 60% · orange under 85% · red 85% and over', font=font(13), fill=FAINT)
    image.save(output_path, format='PNG')
