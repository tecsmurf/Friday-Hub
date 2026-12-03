# Friday "Jarvis mode": test checklist for your PC

These steps cover PR #4 (https://github.com/tecsmurf/Friday-Hub/pull/4), which also includes voice from PR #3. Merge #4 first, then pull `main`.

## 1. Setup (one command, about 5 to 10 minutes the first time)
In PowerShell, from the Friday-Hub folder:
```
git pull
powershell -ExecutionPolicy Bypass -File scripts\install-windows.ps1
```
- [ ] It ends with "All set" or a short "Still to do" list
- [ ] The mic test says "Microphone works" and shows "I heard: ..." with roughly what you said
- [ ] You heard "Voice is set up..."
- [ ] For free-form questions, have Ollama running with `ollama pull qwen3:4b` (or set OPENROUTER_API_KEY)
- [ ] Optional: `friday calendar connect --credentials <file>` (steps are in the README under Google Calendar)

## 2. Try it in a terminal first: `friday start`
- [ ] It says "Good afternoon. Friday is online."
- [ ] "Friday, what time is it?"
- [ ] "Friday, add a todo: buy milk", then "Friday, show my todos"
- [ ] "Friday, book the dentist tomorrow at 3 p.m."
- [ ] "Friday, good morning" (reads your day)
- [ ] "Friday, cancel my dentist appointment": it asks out loud, you say "yes"
- [ ] "Friday, mark buy milk as done"
- [ ] "Friday, remind me to stretch in 2 minutes": after 2 minutes it speaks and shows a popup
- [ ] "Friday, who wrote Hamlet?" (needs Ollama)
- [ ] "Friday, research the best budget 4K monitors" (says "On it", then gives a summary)
- [ ] Talking without saying "Friday" first does nothing
- [ ] Friday doesn't react to its own voice
- [ ] Ctrl+C stops it

## 3. Start at log-on
- [ ] `friday autostart status` shows Installed (setup did this)
- [ ] Sign out and back in. With no window open, "Friday, what time is it?" gets a spoken answer
- [ ] If nothing happens, send me `data\logs\friday.log` (`friday config` shows Friday's home folder)

If Friday cuts you off, raise `voice.silence_seconds` in friday.yaml. If it misses you or reacts to noise, set `voice.energy_threshold` (0.02 to 0.06).

## 4. New since the first version (same PR #4)
Fill in `profile:` (name, age, gender, phone, email), `assistant: location:` and, if you like, `desktop: projects:` in friday.yaml first.

Tickets (Friday stops at payment, and you pay yourself):
- [ ] `friday web login irctc.co.in` (sign in once), then: "Friday, book a train ticket from Delhi to Mumbai on Friday". A browser opens, it searches, asks you before "Book now"/submitting, and stops at payment
- [ ] "Friday, book 2 tickets for <a movie> tonight in <your city>" on BookMyShow
- [ ] Check it never types into a card or UPI box

Your PC:
- [ ] "Friday, open Spotify", "open my downloads", "open YouTube", "volume down", "lock my computer"
- [ ] "Friday, in my <project> project, add a README" (after adding the project to `desktop: projects:`)

Everyday:
- [ ] "Friday, what's the weather tomorrow?", "what's the news?"
- [ ] "Friday, remember that my locker code is 4512", then "what do you remember about my locker?"
- [ ] "Friday, set a 1 minute timer" (it speaks when it's done), "wake me up at 7"
- [ ] "Friday, play lofi music", "pause", "next song"
- [ ] Right after an answer, say a follow-up without "Friday"

Messages (`friday web login web.whatsapp.com` and `friday web login mail.google.com` first):
- [ ] "Friday, send a WhatsApp to <someone> saying test": it reads the message back and only sends after you say yes
- [ ] "Friday, check my email"
- [ ] Copy some text, then "Friday, summarize my clipboard"

Calls (optional, needs the audio setup in `friday calls setup`):
- [ ] `friday calls practice`: play the caller and leave a message, then `friday calls messages`
- [ ] Set `calls: mode: announce`, run `friday start` and ring your phone: Friday says who's calling, then "Friday, decline"
- [ ] With the virtual cables set up: `calls: mode: receptionist`, ring your phone, and leave a message with Friday

## 5. Added overnight
- [ ] "Friday, when I say good night, read tomorrow's agenda and lock my computer", then "Friday, good night"
- [ ] "Friday, plan my day"
- [ ] "Friday, find my resume pdf" and "open my resume pdf"
- [ ] "Friday, how's my battery?"
- [ ] `ollama pull qwen2.5vl:3b`, open an error message, then "Friday, explain this error"
- [ ] "Friday, what can you do?"
- [ ] "Friday, add milk and eggs to my shopping list", then "what's on my shopping list?"
- [ ] "Friday, show my reminders", then "cancel my reminder to <something>"
- [ ] "Friday, move my <appointment> to Friday 4pm": it asks first
- [ ] Add a number under `contacts:` in friday.yaml, then "Friday, call <name>": it asks, then Phone Link dials
- [ ] "Friday, set the volume to 30", "close notepad", "shut down the computer" then say no
- [ ] "Friday, what's 15% of 2400?", "convert 5 km to miles", "100 dollars in rupees", "how many days until Christmas?"
- [ ] "Friday, focus for 25 minutes": a break reminder comes at the end
- [ ] "Friday, Mom's birthday is on 5 March", then "when is Mom's birthday?"
- [ ] "Friday, I spent 450 on groceries", then "how much did I spend this month?"
- [ ] In the evening: "Friday, what did I get done today?"
- [ ] When a reminder goes off: "Friday, snooze". After any answer: "Friday, repeat that"
- [ ] "Friday, take a screenshot" (check Pictures\Screenshots), "read my clipboard"
- [ ] On battery, let it drop to 20%: Friday tells you to plug in
- [ ] "Friday, set brightness to 40", "turn on dark mode", "show desktop", "start a stopwatch" then "stop the stopwatch"
- [ ] "Friday, log my workout", then "what is my workout streak?" and "how are my habits?"
- [ ] "Friday, read me the article on bbc.com", and with a web page open, "Friday, summarize this page"

## 6. Built on the laptop (3 Dec)
Everything lives in `C:\Users\adity\Friday-Hub`; run commands as `.\.venv\Scripts\python.exe -m friday ...`.
- [ ] Unmute the mic (Windows had it muted). `friday start` says so out loud if it's muted
- [ ] `friday orb --demo`: the orb cycles idle, listening, thinking, speaking. `friday start` opens it automatically (`ui.orb`)
- [ ] `friday orb --say "नमस्ते आदित्य"`: Friday speaks Hindi (Priyamvada voice) and the ring moves with her voice
- [ ] "Friday, भारत की राजधानी क्या है?": a Hindi answer (Gemma 3 4B)
- [ ] "Friday, मुझे समझाओ कि बारिश कैसे होती है": translated, solved by Qwen3 4B, answered in Hindi
- [ ] "Friday, what's the latest news about ISRO?": searches the web and answers from it (`friday brain ask ...` shows the sources)
- [ ] "Friday, my sister is Riya", then "what do you remember about my sister?", then "forget my sister"
- [ ] After a wrong answer: "Friday, that's wrong, it's ...": the correction is used next time (`friday brain memories`)
- [ ] `friday gmail connect` once (enable the Gmail API in the same Google Cloud project as Calendar), then "Hello Friday, what are the updates of today?"
