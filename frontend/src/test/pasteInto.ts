import userEvent from "@testing-library/user-event";

/**
 * Puts `text` into a field in one go, as a person who pastes it. Typing sends every key through the whole form, which
 * redraws at each: a form's worth of values took a third of a test's 20 s on a busy PC, and all of them on a slower one
 * (JSW-175). For a test of what a form does with its values, which types one of them all the same: pasted whole, a form
 * nobody can type into passes. A test of what happens while one types keeps `type`.
 */
export async function pasteInto(field: HTMLElement, text: string): Promise<void> {
  await userEvent.click(field);
  await userEvent.paste(text);
}
