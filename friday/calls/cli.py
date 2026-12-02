"""`friday calls`: practise with the receptionist, read messages, set up Phone Link."""

import sys

import typer
from rich.markup import escape
from rich.text import Text

from friday.display import console, show_error, show_info

calls_app = typer.Typer(help="Phone calls: announce callers and take messages with a local AI receptionist.",
                        no_args_is_help=True)


def _ok(message: str) -> None:
    console.print(Text("  ✓ ", style="bold green") + Text(message))


@calls_app.command("practice")
def practice(
    typed: bool = typer.Option(False, "--type", "-t", help="Type what the caller says instead of speaking"),
    caller: str = typer.Option("Practice caller", "--caller", help="Name the phone would show"),
):
    """Play the caller yourself (your mic and speakers) to hear how Friday answers."""
    from friday.calls.receptionist import Receptionist, run_call
    from friday.voice.speech import get_speaker

    speaker = get_speaker()

    def speak(text: str) -> None:
        console.print(Text(f"  Friday: {text}", style="bright_cyan"))
        try:
            speaker.say(text)
        except Exception as exc:
            console.print(Text(f"  (couldn't speak: {exc})", style="dim"))

    if typed:
        def listen() -> str:
            try:
                return console.input("[bold]  Caller:[/] ").strip()
            except EOFError:
                return "bye"
        record = run_call(Receptionist(caller=caller), speak, listen, notify_owner=False)
    else:
        from friday.voice.listen import ListenSettings, Microphone, Transcriber, VoiceUnavailable, calibrate, utterances

        try:
            transcriber = Transcriber()
            with console.status("[bright_blue]Loading speech model...[/]"):
                transcriber.load()
            settings = ListenSettings.from_config()
            with Microphone() as mic:
                if not settings.threshold:
                    settings.threshold = calibrate(mic.blocks())

                def listen() -> str:
                    mic.flush()
                    audio = next(utterances(mic.blocks(), settings, once=True), None)
                    text = transcriber.transcribe(audio) if audio is not None else ""
                    console.print(Text(f"  Caller: {text or '(silence)'}", style="bold"))
                    return text

                def speak_muted(text: str) -> None:
                    mic.muted = True
                    try:
                        speak(text)
                    finally:
                        mic.flush()
                        mic.muted = False

                record = run_call(Receptionist(caller=caller), speak_muted, listen, notify_owner=False)
        except VoiceUnavailable as exc:
            show_error(f"{exc}\n  Try: friday calls practice --type")
            raise typer.Exit(1) from None
    _ok(f"Message saved: {record.summary()}")


@calls_app.command("messages")
def messages(count: int = typer.Option(10, "--count", "-n", min=1)):
    """Show the latest messages Friday took."""
    from friday.calls.receptionist import load_messages

    records = load_messages(limit=count)
    if not records:
        show_info("No messages yet.")
        return
    for record in reversed(records):
        flag = "[red]urgent[/] " if record.urgent else ""
        console.print(f"  {escape(record.started.replace('T', ' '))}  {flag}{escape(record.summary())}")


@calls_app.command("answer")
def answer_cmd():
    """Answer the ringing Phone Link call."""
    from friday.calls import phonelink

    try:
        ok = phonelink.answer()
    except phonelink.CallsUnavailable as exc:
        show_error(str(exc))
        raise typer.Exit(1) from None
    (_ok if ok else show_info)("Answered." if ok else "No call is ringing.")


@calls_app.command("decline")
def decline_cmd():
    """Decline the ringing Phone Link call."""
    from friday.calls import phonelink

    try:
        ok = phonelink.decline()
    except phonelink.CallsUnavailable as exc:
        show_error(str(exc))
        raise typer.Exit(1) from None
    (_ok if ok else show_info)("Declined." if ok else "No call is ringing.")


@calls_app.command("status")
def status_cmd():
    """Check whether Friday can see Phone Link, and show the audio devices."""
    from friday.calls import handler, phonelink
    from friday.voice.listen import Microphone

    console.print(f"  [cyan]Mode:[/] {escape(handler.mode())} (calls.mode in friday.yaml: off | announce | receptionist)")
    if sys.platform == "win32":
        try:
            state = phonelink.probe()
            show_info("A call is ringing now." if state.get("incoming") else
                      "Phone Link reachable; no call ringing. Ring your phone to test.")
        except phonelink.CallsUnavailable as exc:
            show_error(str(exc))
    else:
        show_info("Answering real calls needs Windows and Phone Link; `friday calls practice` works anywhere.")
    try:
        import sounddevice as sd

        devices = [f"{i}: {d['name']} ({'in' if d['max_input_channels'] else ''}"
                   f"{'/' if d['max_input_channels'] and d['max_output_channels'] else ''}"
                   f"{'out' if d['max_output_channels'] else ''})" for i, d in enumerate(sd.query_devices())]
    except Exception:
        devices = Microphone.devices()
    if devices:
        console.print("  [cyan]Audio devices:[/]")
        for line in devices:
            console.print(f"    {escape(line)}")


SETUP_STEPS = """[bold bright_cyan]Let Friday answer your phone (free, all local)[/]

1. Install Phone Link on the PC and "Link to Windows" on your phone; pair them over Bluetooth
   and allow calls. Ring your phone once: the call should ring on the PC.
2. Install two free virtual audio cables, e.g. VB-Audio "VoiceMeeter" (gives VoiceMeeter Input
   and VoiceMeeter Aux Input), from https://vb-audio.com.
3. Windows Settings > System > Sound > Volume mixer, Phone Link:
     Output device -> cable A input   (the caller's voice goes to Friday)
     Input device  -> cable B output  (Friday's voice goes to the caller)
4. In friday.yaml:
     calls:
       mode: receptionist        # or announce: Friday tells you who's calling
       audio:
         from_caller: "cable A output name or number"
         to_caller: "cable B input name or number"
   `friday calls status` lists the device names and numbers.
5. Try it: `friday calls practice` (you play the caller), then a real call while `friday start` runs.
"""


@calls_app.command("setup")
def setup_cmd():
    """Steps to route Phone Link calls through Friday."""
    console.print(SETUP_STEPS)


def register(app: typer.Typer) -> None:
    app.add_typer(calls_app, name="calls")
