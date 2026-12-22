import { useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { EXTENSION_ORIGIN, readMessage, type PageChoice, type PanelMessage, type PickedElement } from "../../lib/extension";

/** What the extension adds to a playground's chat, in its side panel: the page beside it, and the hands to choose in it. */
export type PageTools = {
  /** The page's address, to go with the next message; null once removed (until the message is sent), or unknown yet. */
  address: string | null;
  element: PickedElement | null;
  /** What the person is choosing in the page now. */
  choosing: PageChoice | null;
  problem: { why: "leave" | "page"; shortcut: string } | null;
  /** Pictures of the page, as they are taken; returns the unsubscribe. */
  onPicture: (take: (file: File) => void) => () => void;
  pick: () => void;
  takePicture: () => void;
  cancel: () => void;
  removeAddress: () => void;
  removeElement: () => void;
  /** The message went, with what these tools held as it was sent: that element goes, one picked since stays for the next
   * message; the address, if it was left out of this one, goes with the next again. */
  sent: () => void;
};

const say = (message: PanelMessage) => window.parent.postMessage(message, EXTENSION_ORIGIN);

/**
 * The extension's side of a playground's chat, or null when the page isn't in its panel (a tab of its own). Hears the
 * extension alone: a message from its origin, sent by the page that frames this one.
 */
export function usePageTools(): PageTools | null {
  const { i18n } = useTranslation();
  const [connected, setConnected] = useState(false);
  const [address, setAddress] = useState<string | null>(null);
  const [addressRemoved, setAddressRemoved] = useState(false);
  const [element, setElement] = useState<PickedElement | null>(null);
  const [choosing, setChoosing] = useState<PageChoice | null>(null);
  const [problem, setProblem] = useState<PageTools["problem"]>(null);
  const [takers] = useState(() => new Set<(file: File) => void>());
  const shots = useRef(0);

  useEffect(() => {
    if (window.parent === window) return;
    const hear = (event: MessageEvent) => {
      if (event.origin !== EXTENSION_ORIGIN || event.source !== window.parent) return;
      const message = readMessage(event.data);
      if (message === null) return;
      setConnected(true);
      if (message.type === "jsw:address") setAddress(message.address === "" ? null : message.address);
      if (message.type === "jsw:mode") {
        setChoosing(message.mode);
        if (message.mode !== null) setProblem(null);
      }
      if (message.type === "jsw:element") setElement(message.element);
      if (message.type === "jsw:problem") setProblem({ why: message.why, shortcut: message.shortcut });
      if (message.type === "jsw:picture") {
        shots.current += 1;
        const file = new File([message.picture], `page-${shots.current}.png`, { type: "image/png" });
        for (const take of takers) take(file);
      }
    };
    window.addEventListener("message", hear);
    say({ type: "jsw:ready", language: i18n.language });
    return () => window.removeEventListener("message", hear);
  }, [i18n.language, takers]);

  // Esc in the panel ends a choice in the page: the focus is still here, where its button was pressed.
  useEffect(() => {
    if (choosing === null) return;
    const onKey = (event: KeyboardEvent) => { if (event.key === "Escape") say({ type: "jsw:cancel" }); };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [choosing]);

  if (!connected) return null;
  return {
    address: addressRemoved ? null : address,
    element,
    choosing,
    problem,
    onPicture: (take) => { takers.add(take); return () => { takers.delete(take); }; },
    pick: () => say({ type: "jsw:pick" }),
    takePicture: () => say({ type: "jsw:take-picture" }),
    cancel: () => say({ type: "jsw:cancel" }),
    removeAddress: () => setAddressRemoved(true),
    removeElement: () => setElement(null),
    // `element` and `addressRemoved` are this render's: the sender calls the `sent` it had when it sent.
    sent: () => {
      setElement((now) => (now === element ? null : now));
      if (addressRemoved) setAddressRemoved(false);
    },
  };
}
