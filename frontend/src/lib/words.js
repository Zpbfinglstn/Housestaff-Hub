/**
 * The program's word for its trainees — the `trainee_word` setting — in the
 * forms user-visible text needs. Set from the session (AuthContext.startSession);
 * 'fellow' until a session says otherwise, so the signed-out screens and any
 * pre-session render still read naturally.
 */
const CHOICES = ['fellow', 'resident', 'trainee'];

let word = 'fellow';

/**
 * Singular, plural and their capitalised forms. Plurals are regular: every
 * choice takes an 's'. Pass a word to render against a choice that is not in
 * the session yet (the setup page's own select).
 */
export function wordForms(value = word) {
  const one = CHOICES.includes(value) ? value : 'fellow';
  const many = `${one}s`;
  const capitalise = (text) => text.charAt(0).toUpperCase() + text.slice(1);
  return { one, many, One: capitalise(one), Many: capitalise(many) };
}

/** Who uploaded a document, inside a sentence: { role, name } as the API sends it. */
export function uploaderName({ role, name }) {
  return name ?? (role === 'chief' ? 'a chief' : `a ${wordForms().one} (shared login)`);
}

/** Record the signed-in program's choice; an unknown word falls back to fellow. */
export function setTraineeWord(value) {
  word = CHOICES.includes(value) ? value : 'fellow';
}