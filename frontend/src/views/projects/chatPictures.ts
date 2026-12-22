import { useEffect, useRef, useState } from "react";

/** What the server takes (`core/files.py`, `core/playground_chat.py`): checked here first, to say it before sending. */
export const PICTURE_TYPES = ["image/png", "image/jpeg", "image/gif", "image/webp"] as const;
export const PICTURE_MAX_MB = 10;
export const PICTURES_MAX = 5;

/** A picture waiting in the composer: the file and the address of its preview, revoked once it leaves. */
export type PendingPicture = { id: number; file: File; url: string };

/** Why a picked file wasn't taken: a key under `playgrounds.chat.pictures`, and its name. */
export type PictureRefusal = { why: "notImage" | "tooLarge" | "tooMany"; name: string };

/** The files that can join `held` pictures, in order, and why each other one can't. A file whose type the browser
 * doesn't know is taken: the server reads its bytes. */
export function sortPicked(files: readonly File[], held: number): { taken: File[]; refused: PictureRefusal[] } {
  const taken: File[] = [];
  const refused: PictureRefusal[] = [];
  for (const file of files) {
    const why = file.type !== "" && !(PICTURE_TYPES as readonly string[]).includes(file.type) ? "notImage"
      : file.size > PICTURE_MAX_MB * 1024 * 1024 ? "tooLarge"
        : held + taken.length >= PICTURES_MAX ? "tooMany" : null;
    if (why === null) taken.push(file);
    else refused.push({ why, name: file.name });
  }
  return { taken, refused };
}

/** The pictures a paste brings: none when it has text, which stays a text paste (a spreadsheet's or a document's copy
 * carries a picture of the same words). */
export function pastedPictures(data: DataTransfer): File[] {
  if (data.getData("text/plain") !== "") return [];
  return [...data.files].filter((file) => file.type.startsWith("image/"));
}

/** The composer's pictures: add, remove, and what the last add refused. Previews are object URLs, each revoked when its
 * picture is removed (or sent), the rest when the composer goes. */
export function usePendingPictures() {
  const [pictures, setPictures] = useState<PendingPicture[]>([]);
  const [refused, setRefused] = useState<PictureRefusal[]>([]);
  const urls = useRef(new Set<string>());
  const nextId = useRef(0);
  useEffect(() => {
    const live = urls.current;
    return () => { for (const url of live) URL.revokeObjectURL(url); live.clear(); };
  }, []);
  const add = (files: readonly File[]) => {
    const sorted = sortPicked(files, pictures.length);
    const added = sorted.taken.map((file) => {
      const url = URL.createObjectURL(file);
      urls.current.add(url);
      return { id: nextId.current++, file, url };
    });
    setPictures((before) => [...before, ...added]);
    setRefused(sorted.refused);
  };
  /** Take these out: one removed, or the ones a message just took (never one added meanwhile). */
  const remove = (gone: readonly PendingPicture[]) => {
    for (const { url } of gone) { URL.revokeObjectURL(url); urls.current.delete(url); }
    const ids = new Set(gone.map((p) => p.id));
    setPictures((before) => before.filter((p) => !ids.has(p.id)));
    setRefused([]);
  };
  return { pictures, refused, add, remove };
}
