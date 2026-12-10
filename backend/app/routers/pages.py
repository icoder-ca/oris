"""The public pages the App Store asks for: privacy, support, terms.

Plain HTML served by the API so they live at an address we own.
"""
from __future__ import annotations

from html import escape

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse

from ..config import Settings
from ..deps import AppContext, get_ctx

router = APIRouter()

UPDATED = "December 10, 2026"

STYLE = """
:root{color-scheme:light dark;--ink:#111;--soft:#666;--bg:#f7f7f8;--line:#e3e3e6}
@media(prefers-color-scheme:dark){:root{--ink:#f2f2f3;--soft:#9a9aa0;--bg:#0c0c0e;--line:#26262a}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:300 17px/1.6 "Helvetica Neue",Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
main{max-width:680px;margin:0 auto;padding:72px 24px 96px}
.brand{font-weight:500;letter-spacing:.28em;font-size:13px;text-transform:uppercase;color:var(--soft)}
h1{font-weight:200;font-size:44px;line-height:1.1;margin:18px 0 6px;letter-spacing:-.01em}
h2{font-weight:500;font-size:19px;margin:44px 0 8px}
p,li{color:var(--ink)}
.meta{color:var(--soft);font-size:15px}
ul{padding-left:20px}
li{margin:6px 0}
a{color:inherit;text-underline-offset:3px}
table{width:100%;border-collapse:collapse;margin:12px 0;font-size:15.5px}
td,th{text-align:left;vertical-align:top;padding:10px 12px 10px 0;border-bottom:1px solid var(--line)}
th{font-weight:500}
footer{margin-top:64px;padding-top:20px;border-top:1px solid var(--line);color:var(--soft);font-size:14px}
footer a{margin-right:18px}
"""


def _page(title: str, body: str) -> HTMLResponse:
    html = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(title)} · Oris</title><style>{STYLE}</style></head>
<body><main><div class="brand">Oris</div>
{body}
<footer><a href="/privacy">Privacy</a><a href="/support">Support</a><a href="/terms">Terms</a></footer>
</main></body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "public, max-age=600"})


def _contact(settings: Settings) -> str:
    email = settings.support_email
    if email:
        e = escape(email)
        return f'<a href="mailto:{e}">{e}</a>'
    return "the form in the app under Profile › Send feedback"


@router.get("/privacy", include_in_schema=False)
async def privacy(ctx: AppContext = Depends(get_ctx)) -> HTMLResponse:
    who = escape(ctx.settings.legal_name)
    return _page("Privacy Policy", f"""
<h1>Privacy Policy</h1>
<p class="meta">Last updated {UPDATED}</p>
<p>Oris is a live interpreter for iPhone, made by {who}. This page says what Oris collects, why, who receives it, and how to remove it.</p>

<h2>In short</h2>
<ul>
<li>Oris uses your data only to interpret for you and to run your account. It is never sold and never used for advertising or tracking.</li>
<li>Audio leaves your iPhone only after you allow it in the app. You can instead keep everything on the iPhone with Apple’s built-in models.</li>
<li>You can delete your account and everything stored with it from inside the app at any time.</li>
</ul>

<h2>What Oris collects</h2>
<table>
<tr><th>Data</th><th>Why</th></tr>
<tr><td>Conversation audio</td><td>Sent live to be transcribed and translated when you use Oris cloud. It is processed as a stream and is not stored by the Oris server.</td></tr>
<tr><td>Transcripts and translations</td><td>Saved to your account so your Sessions appear on your devices. Turn this off in Profile and they stay on your iPhone only. You can delete any or all of them.</td></tr>
<tr><td>Name and email from Sign in with Apple</td><td>To create and recognise your account. Apple lets you hide your email; Oris works the same either way.</td></tr>
<tr><td>Account ID and an install identifier</td><td>To keep you signed in and to count minutes used.</td></tr>
<tr><td>A device check from Apple (DeviceCheck)</td><td>To give free welcome minutes once per iPhone. It does not identify you or the device to us beyond two yes/no values held by Apple.</td></tr>
<tr><td>Purchase status</td><td>To know which plan is active. Payments are handled by Apple; Oris never sees your card.</td></tr>
<tr><td>Minutes used, language pair and engine</td><td>To meter your plan and keep the service working.</td></tr>
<tr><td>Feedback you send</td><td>To reply to you and fix problems.</td></tr>
</table>
<p>Oris does not collect your location, contacts, photos, advertising identifier or browsing history, and includes no advertising or analytics SDKs.</p>

<h2>Who receives it</h2>
<table>
<tr><th>Who</th><th>What they receive</th></tr>
<tr><td>Our speech AI provider</td><td>Conversation audio, to transcribe and translate it in real time.</td></tr>
<tr><td>Our language AI provider</td><td>The text of recent lines, to polish a translation or when you ask Oris to explain a line.</td></tr>
<tr><td>Apple</td><td>Sign in, purchases and the device check. On-device mode uses Apple’s speech and translation on your iPhone.</td></tr>
<tr><td>Supabase and Fly.io</td><td>They host the Oris database and server.</td></tr>
</table>
<p>These companies act as processors for Oris and may use the data only to provide their service to us. We do not share data with anyone else, except where the law requires it.</p>

<h2>Other people in the conversation</h2>
<p>Oris hears everyone near the microphone. Please tell the people you are talking with that you are using an interpreter app, and follow local rules about recording.</p>

<h2>Keeping and deleting</h2>
<ul>
<li>Saved sessions stay until you delete them or your account.</li>
<li>Delete account, in Profile, removes your account, sessions and feedback from our servers right away. A record that a subscription or free allowance was used may be kept, without your name or email, to prevent abuse and meet accounting rules.</li>
<li>Server logs are kept for a short time for security and troubleshooting.</li>
</ul>

<h2>Your choices and rights</h2>
<p>You can see, export by copying, and delete your sessions in the app, switch to on-device mode, and delete your account. Depending on where you live you may also have the right to ask for a copy of your data, to correct it, or to object to its use. Write to us and we will answer within 30 days.</p>

<h2>Children</h2>
<p>Oris is not directed to children under 13, and we do not knowingly collect their data.</p>

<h2>Where data is processed</h2>
<p>Oris servers and the companies above operate in the United States and Canada, and may process data in other countries. </p>

<h2>Changes</h2>
<p>If this policy changes in a way that matters, the app will say so before the change applies.</p>

<h2>Contact</h2>
<p>Questions or requests: {_contact(ctx.settings)}.</p>
""")


@router.get("/support", include_in_schema=False)
async def support(ctx: AppContext = Depends(get_ctx)) -> HTMLResponse:
    return _page("Support", f"""
<h1>Support</h1>
<p class="meta">Help with Oris, the live interpreter for iPhone.</p>

<h2>Contact</h2>
<p>Reach us at {_contact(ctx.settings)}. In the app, Profile › Send feedback goes to the same place. We usually reply within two working days.</p>

<h2>Common questions</h2>
<p><b>How do minutes work?</b><br>New accounts get free welcome minutes, then a few free minutes every day. Premium gives 10 hours of interpreting each month; Trip Pass gives 3 hours for one month. Quick phrases and on-device mode use no minutes.</p>
<p><b>How do I cancel?</b><br>Subscriptions are managed by Apple: Settings › your name › Subscriptions › Oris. You keep access until the end of the paid period.</p>
<p><b>I paid but the app shows Free.</b><br>Open Profile › Restore purchases while signed in to the same Apple Account.</p>
<p><b>Refunds.</b><br>Apple handles refunds at <a href="https://reportaproblem.apple.com">reportaproblem.apple.com</a>.</p>
<p><b>Oris doesn’t hear well.</b><br>Check microphone permission in Settings › Oris, hold the iPhone between the speakers, and pick both languages rather than auto-detect in noisy places.</p>
<p><b>How do I delete my account?</b><br>Profile › Delete account. It removes your account and saved sessions from our servers. Cancel any subscription with Apple separately.</p>
""")


@router.get("/terms", include_in_schema=False)
async def terms(ctx: AppContext = Depends(get_ctx)) -> HTMLResponse:
    who = escape(ctx.settings.legal_name)
    return _page("Terms of Use", f"""
<h1>Terms of Use</h1>
<p class="meta">Last updated {UPDATED}</p>
<p>Oris is licensed to you under Apple’s <a href="https://www.apple.com/legal/internet-services/itunes/dev/stdeula/">standard End User License Agreement</a>. These points add to it.</p>
<h2>Subscriptions</h2>
<ul>
<li>Oris Premium is offered as Annual and Monthly plans, and as a one-month Trip Pass. Each includes a set amount of cloud interpreting per billing month, shown in the app before you buy.</li>
<li>Payment is charged to your Apple Account at confirmation. Subscriptions renew automatically unless cancelled at least 24 hours before the period ends. Manage or cancel in your Apple Account settings.</li>
<li>Unused minutes do not carry over.</li>
</ul>
<h2>Using Oris</h2>
<ul>
<li>Machine interpreting can be wrong. Do not rely on Oris for medical, legal, safety or other critical decisions; use a qualified human interpreter.</li>
<li>You are responsible for having the right to capture the conversations you interpret.</li>
<li>Do not misuse the service, resell it, or try to get around its limits.</li>
</ul>
<h2>Contact</h2>
<p>{who} · {_contact(ctx.settings)}</p>
""")
