export const VOICES = Object.freeze({
  "hugh": {
    "name": "Hugh",
    "gender": "male",
    "accent": "uk",
    "gain": -1.8,
    "hash": "36db3b18dcdfe1e5bf7e0bd4828a0d2e7cd80556e2b8cdd03ca3026434457232",
    "bytes": 5340539
  },
  "edwin": {
    "name": "Edwin",
    "gender": "male",
    "accent": "uk",
    "gain": -1.8,
    "hash": "4a6953592d78f0b23dda16c96a7f343d919bfc6cf84baa1cccf661b9bf25e234",
    "bytes": 6503216
  },
  "bryony": {
    "name": "Bryony",
    "gender": "female",
    "accent": "uk",
    "gain": 0.1,
    "hash": "80c0f9e939e64220806622bf9c86d35330fde1dd72bbdb8e535094d94f57d1ab",
    "bytes": 5340541
  },
  "maeve": {
    "name": "Maeve",
    "gender": "female",
    "accent": "uk",
    "gain": 1.4,
    "hash": "c690e522715d142f37f99bec07e1dbe8b7a2f2197b15a55514ee66910f2eeeb1",
    "bytes": 5340540
  },
  "miles": {
    "name": "Miles",
    "gender": "male",
    "accent": "us",
    "gain": 2.8,
    "hash": "ef9d59b43885b8806b100773fae52c086abc2d5afb59c4fcf3e93644856f22b6",
    "bytes": 5340540
  },
  "hadley": {
    "name": "Hadley",
    "gender": "female",
    "accent": "us",
    "gain": 2.2,
    "hash": "045069a58980ad74e141f6f61eb2a0611841dbba5a45a1fa7aac8eed17a4b2dc",
    "bytes": 5340541
  },
  "heart": {
    "name": "Heart",
    "gender": "female",
    "accent": "us",
    "gain": 2.4,
    "hash": "3194a5d447e4f34333f1764d3da4ffab546acee728d57539c887c5b6b4e8eb1a",
    "bytes": 2320277
  }
});

// CHARACTER NARRATOR MAPPING (fix E, 2026-12-22; accent rule added the
// same day at Clay's word): the settled guest design picks the reading
// voice from the character's sex and age band, and that voice follows
// the character for the whole visit. The seven models carry no age
// metadata, so the band first maps to the same age feel the guest pages
// already use (young / middle / older / eldest), the feel maps to a
// voice of the character's sex, and the feel also sets a small speed
// step in the worker (the model graph takes a speed input): young a
// little faster, eldest a little slower. Clay's accent order for the
// default is Irish first, British second; no Irish voice stands in
// this engine (fix E, gap 3), so every default below is a British voice
// of the character's sex. Two British voices stand per sex — women:
// Bryony (middle feel) and Maeve (older); men: Hugh (middle) and Edwin
// (older) — so young takes the middle voice and eldest the older voice,
// each split from its neighbour by the speed step alone. The American
// voices (Miles, Hadley, Heart) stand in the player's list for any
// listener to pick by hand; they are never a character default. The
// voice assignment within a sex is a judgment call, recorded here; no
// model in the set is an age-graded recording.
export const AGE_BANDS = Object.freeze(["under-18","18-29","30-39","40-49","50-59","60-69","70-79","80-89","90+"]);
export const BAND_FEEL = Object.freeze({
  "under-18":"young", "18-29":"young",
  "30-39":"middle", "40-49":"middle",
  "50-59":"older", "60-69":"older",
  "70-79":"eldest", "80-89":"eldest", "90+":"eldest"
});
export const FEEL_SPEED = Object.freeze({young:1.05, middle:1, older:0.95, eldest:0.9});
export const CHARACTER_VOICES = Object.freeze({
  female: Object.freeze({young:"bryony", middle:"bryony", older:"maeve", eldest:"maeve"}),
  male: Object.freeze({young:"hugh", middle:"hugh", older:"edwin", eldest:"edwin"})
});
// narratorFor(sex, band) -> {voice, feel, speed} for a character record.
// Unknown sex reads as female and an unknown band as 30-39, the same
// standing defaults the guest pages keep.
export function narratorFor(sex, band){
  const s = sex === "male" ? "male" : "female";
  const feel = BAND_FEEL[band] || "middle";
  return Object.freeze({voice: CHARACTER_VOICES[s][feel], feel, speed: FEEL_SPEED[feel]});
}
