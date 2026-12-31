# VoiceOver proof

Status: needs QA Mac. This has not been run on a window or with VoiceOver.

On a QA Mac, record the Mac model, macOS version, Blood version, and VoiceOver settings. Build with
`blood --frozen build od_desktop.main -o .build/voiceover-check` and run `.build/voiceover-check`.
The window contains 40 synthetic events and no user data.

1. Turn on VoiceOver. Navigate to the events list and read the first event and its position.
2. Activate **Next events**, navigate into the list, and select an event beyond the first five.
3. Read the selected event detail. Check that its number matches the selected event.
4. Navigate to **Event note**, enter and edit text, then read it back with VoiceOver.
5. Record whether each step worked, the exact event number, and any focus, speech, or scrolling failure.
   Quit the window. A build alone does not pass this proof.
