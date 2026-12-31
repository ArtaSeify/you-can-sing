// Lesson text and exercises. Steps in `notes` and `steps` are semitones above a
// starting note chosen to suit the learner's range.

export const LESSONS = [
  {
    id: "setup",
    title: "Stand, relax, make a sound",
    minutes: 4,
    summary: "Get your body and microphone ready.",
    parts: [
      ["Stand easy", "Put your feet about hip-width apart with your knees loose. Let your shoulders drop and keep your chin level, as if you're looking at someone your own height. If you sit, sit forward with a tall back."],
      ["Let go of tension", "Roll your shoulders a few times. Open and close your jaw gently. Hum quietly and feel the buzz around your lips. Singing shouldn't take force from your throat."],
      ["Look after your voice", "Sip water, warm up before loud or high singing, and rest when you're tired. If singing hurts, or you go hoarse, stop. Hoarseness that lasts more than a few weeks is worth showing a doctor."],
      { kind: "steady", title: "First sound", seconds: 3, text: "Sing “ah” on any note, at the volume of a normal conversation, and hold it for three seconds." },
    ],
  },
  {
    id: "breath",
    title: "Breathe low",
    minutes: 5,
    summary: "The air is what carries the sound.",
    parts: [
      ["Where the breath goes", "Rest a hand on your belly, just above the navel. As you breathe in, let the hand move outward while your shoulders stay still. If your shoulders rise, the breath is too shallow."],
      ["Letting it out slowly", "Good singing uses a thin, steady stream of air. A long “sss” is the easiest way to practice that. Aim for the same loudness from beginning to end."],
      { kind: "breath", title: "Short hiss", inhale: 4, out: 6, text: "Breathe in for four counts, then hiss “sss” for six seconds." },
      { kind: "breath", title: "Longer hiss", inhale: 4, out: 12, text: "The same again, for twelve seconds. Stop early if you feel light-headed." },
    ],
  },
  {
    id: "match",
    title: "Match a note",
    minutes: 6,
    summary: "Hear a note, then find it with your voice.",
    parts: [
      ["Listen first", "Hear the whole note before you sing. Imagine it in your head, then hum it quietly. Only then open up to “ah”."],
      ["Finding your way there", "If you're off, slide slowly until your voice and the note seem to melt together. The dot shows which way to go. Any octave counts, so a deep voice can match a high note further down."],
      { kind: "hold", title: "One note at a time", notes: [0, 2, 4], text: "Listen to each note, then hold it in the green band until the bar fills up." },
      { kind: "hold", title: "Notes that jump around", notes: [4, 0, 7, 2], text: "Now the notes aren't in order. Take your time." },
    ],
  },
  {
    id: "steady",
    title: "Hold it steady",
    minutes: 5,
    summary: "Keep a note from sagging or wobbling.",
    parts: [
      ["Why notes sag", "Notes usually drop at the end because the air runs down. Keep your ribs gently open and keep the air moving right up to the moment you stop."],
      ["Stop cleanly", "End a note by stopping the air, not by closing your throat."],
      { kind: "steady", title: "Five seconds", seconds: 5, text: "Hold one comfortable note for five seconds. Watch how still you can keep the dot." },
      { kind: "steady", title: "Eight seconds", seconds: 8, text: "Take a low, slow breath and go for eight." },
    ],
  },
  {
    id: "slides",
    title: "Slide up and down",
    minutes: 5,
    summary: "Loosen your voice and explore its reach.",
    parts: [
      ["Sirens", "Slide on “woo” like a slow siren. Keep it light and fairly quiet. This stretches your voice gently and is a good warm-up every time you sing."],
      ["If your voice cracks", "A crack is just your voice changing gear. Go more softly through that spot. It smooths out with practice."],
      { kind: "glide", title: "Slide up", direction: "up", span: 7, text: "Slide up smoothly in one breath, without gaps." },
      { kind: "glide", title: "Slide down", direction: "down", span: 7, text: "Now start higher and slide down." },
      { kind: "glide", title: "A bigger slide", direction: "up", span: 11, text: "Go almost a full octave. Think “lighter”, not “louder”, as you rise." },
    ],
  },
  {
    id: "steps",
    title: "Five-note steps",
    minutes: 6,
    summary: "The most useful warm-up there is.",
    parts: [
      ["Do, re, mi, fa, sol", "These five neighbouring notes make up a huge number of tunes. The skill is landing right on each note without sliding into it."],
      ["How to read the picture", "Dashed bars are for listening. Filled bars are for you to sing. Your voice is the moving line: thick green when you're in tune, thin coral when you're off."],
      { kind: "pattern", title: "Three notes", steps: [0, 2, 4, 2, 0], beat: 0.7, rounds: 2, text: "Up three notes and back down." },
      { kind: "pattern", title: "Five notes", steps: [0, 2, 4, 5, 7, 5, 4, 2, 0], beat: 0.6, rounds: 3, text: "All five, starting a little higher each round." },
    ],
  },
  {
    id: "jumps",
    title: "Jump between notes",
    minutes: 6,
    summary: "Leap to a note and land on it.",
    parts: [
      ["Hear it before you leap", "Before a jump, imagine the next note. Keep the air flowing across the gap and don't push harder for the upper note."],
      { kind: "pattern", title: "Skips", steps: [0, 4, 7, 4, 0], beat: 0.7, rounds: 3, text: "Skip over the notes in between. Together these three make a chord." },
      { kind: "pattern", title: "Bigger jumps", steps: [0, 7, 0, 5, 0], beat: 0.75, rounds: 2, text: "Always come home to the same bottom note." },
    ],
  },
  {
    id: "registers",
    title: "Chest voice and head voice",
    minutes: 6,
    summary: "Use the right gear for high and low.",
    parts: [
      ["Two gears", "Put a hand on your chest and say “hey” firmly. You'll feel it buzz: that's chest voice, good for low and strong notes. Now make a soft, high “hoo” like an owl. That lighter sound is head voice."],
      ["Going higher", "Beginners often drag chest voice up until it strains. Let the sound get lighter as you climb. Quiet and easy beats loud and tight."],
      { kind: "glide", title: "Through the gears", direction: "up", span: 11, text: "Start in chest voice and slide up into a light “hoo”." },
      { kind: "hold", title: "Light and high", notes: [7, 9, 7], text: "Match these higher notes softly." },
    ],
  },
  {
    id: "vowels",
    title: "Clear vowels",
    minutes: 5,
    summary: "Vowels carry the tune, consonants the words.",
    parts: [
      ["Sing on the vowel", "Stretch the vowel and tuck the consonants in at the edges: “laaaave”, not “llllv”. Drop your jaw a little more than you do in speech."],
      ["Keep it even", "Go from “ah” to “eh” to “ee” to “oh” to “oo” on one note. Move your lips and tongue but leave the breath alone."],
      { kind: "steady", title: "Change the vowel, keep the note", seconds: 7, text: "Hold one note for seven seconds while you slowly move through ah, eh, ee, oh, oo." },
      { kind: "pattern", title: "Five notes on “no”", steps: [0, 2, 4, 5, 7, 5, 4, 2, 0], beat: 0.55, rounds: 2, text: "Sing “no” on every note and keep the round “oh” shape throughout." },
    ],
  },
  {
    id: "phrases",
    title: "Sing whole phrases",
    minutes: 6,
    summary: "Plan your breaths, then sing a real song.",
    parts: [
      ["Breathe where you'd pause", "Read the lyrics aloud first. Breathe where you'd naturally pause in speech, and take in only what the next line needs."],
      ["Tell someone something", "Picture who the words are for. Sing the important word in each line a touch stronger. That does more for a song than any trick."],
      { kind: "pattern", title: "One long line", steps: [0, 0, 2, 4, 4, 2, 5, 4, 2, 0], beat: 0.55, rounds: 2, text: "Sing the whole line in one breath." },
      ["Now a song", "Open Songs and pick a starter song marked as a great fit. Sing it once with the singer's voice turned up, then turn the singer down and carry it yourself."],
    ],
  },
];
