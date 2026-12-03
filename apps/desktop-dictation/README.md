# Desktop dictation for Pop!_OS

Place the caret in a text field and hold **Super + Left Alt**. A blue and lavender outline marks the window that was active when recording began. Its lower edge and the waveform on the bottom card follow the microphone. The card shows the words as Parakeet recognizes them. Release either key to finish, then let both keys up for insertion. Press **Esc** during a hold to cancel it.

Speech recognition runs locally. The service uses the English Parakeet Unified 0.6B Q8_0 model, Silero voice detection, the native `transcribe.cpp` engine with automatic Vulkan GPU acceleration (falling back to CPU if GPU setup fails), and a microphone accessible through PulseAudio or PipeWire’s PulseAudio service. Each hold records up to five minutes. Audio stays in memory. The recognizer pre-warms its shaders on startup and stays warm for 15 minutes between holds.

## Install

On a Pop!_OS X11 desktop, run:

```sh
apps/desktop-dictation/install.sh
```

The installer downloads the pinned engine, verifies model hashes, and starts the user service. When T3 Code already has verified Parakeet and Silero GGUF models in `~/.t3/userdata/speech/models`, desktop dictation reuses them directly and removes any duplicate copy in `${XDG_DATA_HOME:-$HOME/.local/share}/desktop-dictation/models`. Otherwise it downloads them into `${XDG_DATA_HOME:-$HOME/.local/share}/desktop-dictation/models` (or copies from a directory argument passed to `install.sh`). For model provenance and terms, see the [Parakeet model card](https://huggingface.co/handy-computer/parakeet-unified-en-0.6b-gguf) and the [Silero model card](https://huggingface.co/handy-computer/silero-vad-v6.2-gguf).

The desktop overlay uses system Python 3, GTK 3, PyGObject, pycairo, python-xlib and `parec`. It registers its bundled Inter typeface inside its own process. Use `systemctl --user status desktop-dictation` to check the service and `journalctl --user -u desktop-dictation` for diagnostics. Disable it with `systemctl --user disable --now desktop-dictation`.

## Words and cleanup

The preview and final transcript use the same cleanup. Fillers and silence filtering are enabled by default. To set a preferred spelling, create `~/.config/desktop-dictation/settings.json`. Changes apply on the next hold.

```json
{
  "speechCustomWords": [{"term": "Pop!_OS", "aliases": ["pop os"]}],
  "speechRemoveFillerWords": true,
  "speechSilenceFiltering": true
}
```

## Insertion and recovery

Every dictation always attempts to auto-paste into the currently focused window. Dictation never pauses auto-pasting for an application. If a single hold cannot paste cleanly, such as when recognition stops early, a paste shortcut is occupied, the clipboard cannot be backed up, or the field cannot consume a paste, the overlay holds that transcript and offers **Copy** while future holds keep auto-pasting normally.

Dictation sends one paste shortcut directly to the focused X11 window after rechecking the window and its owner. Some editors include the paste shortcut's timestamp. Others, including Chrome, request clipboard formats and text in several steps without a timestamp. After the first untagged text read, dictation waits for a 350 ms gap in the app's requests before restoring the clipboard. A new dictation started during that window waits for the previous paste to finish.

Once the dictated words appear in the editor, you can type, delete text, navigate with Enter, Tab, Escape, or arrow keys, or press the app's usual paste shortcut to insert your previous clipboard contents. Chrome also supports **Ctrl+Shift+V** to paste as plain text. If the app requests more data after you edit or navigate, or is still negotiating at the 1.8 second deadline, dictation restores the previous clipboard and keeps that transcript on the **Copy** card without blocking later dictations.

When dictation detects a conflicting shortcut, it offers **Copy** before changing the clipboard. When you press **Ctrl+V** yourself, a desktop shortcut reserved by the window manager can take precedence over the editor's paste command.

After you release the shortcut, **Waiting for app** keeps the finished transcript visible. If the editor ignores the window-addressed shortcut or never reads the paste, dictation restores the previous clipboard after 1.8 seconds. The card shows **App didn’t read the paste** and offers **Copy**. Copying puts the transcript on the clipboard immediately so you can paste it right away.

On Pop!_OS X11, Firefox 138, gedit 41 and GNOME Terminal 3.44 requested the clipboard with timestamps that dictation could not match to the original paste. In those versions, choose **Copy** and paste into the intended field with **Ctrl+V** in Firefox or gedit and **Ctrl+Shift+V** in GNOME Terminal. The previous clipboard stays intact until you choose **Copy**.

For a screenshot copied with GTK's standard image command on Pop!_OS, dictation restores a lossless PNG with the original pixels and transparency. For mixed selections, it backs up each supported format, including editable project data. If a payload uses 32-bit X11 elements, is unavailable, or exceeds the backup limit, the original clipboard stays in place and the overlay offers **Copy**.

Verified pastes close the overlay automatically while keeping the latest transcript available from **Last Dictation** in the application launcher and recent transcripts in **Dictation History**. **Sent to app** means the editor read the transcript and keeps **Copy** available for four seconds when confirmation cannot auto-close. Clicking **×** removes that transcript from recall. Transcripts waiting for recovery stay available until you copy or dismiss them, or lock the screen.

## Testing

Run `/usr/bin/python3 apps/desktop-dictation/test_x11.py` with Xvfb and xdotool on PATH. The fixture creates a private X server, supplies audio and verifies input, focus, clipboard and overlay behavior. Pass `--chrome` for browser fields in a throwaway profile with extensions disabled. Add `--real-model` to dictate three different recordings into those fields using the installed local engine.
