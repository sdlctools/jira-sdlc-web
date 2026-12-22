/**
 * What the extension runs in a playground's page. Each function is sent there on its own (`chrome.scripting` with
 * `func`), so each holds all it needs and uses nothing outside itself. They run in the extension's isolated world: the
 * page's scripts can't call them or read what they hold. `componentNames` alone runs in the page's own world, where
 * React keeps its names, and what it returns is taken as the page's words.
 *
 * The page isn't trusted: events its scripts make (`isTrusted` false) are ignored, what is drawn is in closed shadow
 * roots, and results go back to the extension alone.
 */

/** The button in the page's corner. Clicking it asks the extension to open this tab's panel, no more. */
export function showButton(words) {
  document.getElementById("jsw-playground-chat")?.remove();
  const host = document.createElement("div");
  host.id = "jsw-playground-chat";
  host.style.cssText = "all: initial; position: fixed; bottom: 16px; right: 16px; z-index: 2147483646;";
  const root = host.attachShadow({ mode: "closed" });
  const style = document.createElement("style");
  style.textContent = `
    div { position: relative; }
    button { all: unset; box-sizing: border-box; cursor: pointer; display: grid; place-items: center; border-radius: 50%; }
    button:focus-visible { outline: 3px solid #fff; box-shadow: 0 0 0 5px #1f5fbf; }
    .open { width: 40px; height: 40px; background: #1f5fbf; color: #fff; border: 1px solid #fff; box-shadow: 0 2px 8px rgb(0 0 0 / .35); }
    .open:hover { background: #174a96; }
    .hide { position: absolute; top: -10px; right: -10px; width: 24px; height: 24px; background: #fff; color: #222; border: 1px solid #666; font: 16px/1 sans-serif; opacity: 0; }
    div:hover .hide, .hide:focus-visible { opacity: 1; }
    @media print { div { display: none; } }`;
  const box = document.createElement("div");
  const button = (name, label, onClick) => {
    const made = document.createElement("button");
    made.type = "button";
    made.className = name;
    made.title = label;
    made.setAttribute("aria-label", label);
    made.addEventListener("click", (event) => {
      if (!event.isTrusted) return;
      event.stopPropagation();
      // Throws once the extension was reloaded or removed: this button is an old copy's then.
      try {
        onClick();
      } catch {
        host.remove();
      }
    });
    box.append(made);
    return made;
  };
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [name, value] of Object.entries({ viewBox: "0 0 24 24", width: "22", height: "22", fill: "currentColor", "aria-hidden": "true" })) svg.setAttribute(name, value);
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  path.setAttribute("d", "M4 3h16a2 2 0 0 1 2 2v11a2 2 0 0 1-2 2H8l-5 4V5a2 2 0 0 1 1-2zm3 5v2h10V8zm0 4v2h7v-2z");
  svg.append(path);
  button("open", words.open, () => void chrome.runtime.sendMessage({ type: "open" })).append(svg);
  button("hide", words.dismiss, () => {
    void chrome.runtime.sendMessage({ type: "dismiss" });
    host.remove();
  }).textContent = "×";
  root.append(style, box);
  document.documentElement.append(host);
}

export function removeButton() {
  document.getElementById("jsw-playground-chat")?.remove();
}

/** Out of the picture while the page is captured, and back. Resolves once the page is painted without it. */
export function hideButton(hidden) {
  const host = document.getElementById("jsw-playground-chat");
  if (host !== null) host.style.visibility = hidden ? "hidden" : "visible";
  return new Promise((resolve) => requestAnimationFrame(() => requestAnimationFrame(() => resolve(true))));
}

/** Ends a pick or a drag under way in this page, as Esc does. */
export function cancelChoice() {
  globalThis.jswCancelChoice?.();
}

/** A key pressed in the panel, for the choice under way in this page: the focus stays there, so the page gets no keys. */
export function pressKey(key) {
  globalThis.jswPressKey?.(key);
}

/**
 * Lets the person choose an element: the one under the pointer is outlined, a click picks it (the page never gets the
 * click), the arrow keys move to its parent, first child and neighbours, Enter picks, Esc cancels. Resolves to what
 * the element is, every part of it the page's own words and cut short, or null when cancelled.
 */
export function pickElement(words) {
  globalThis.jswCancelChoice?.();
  const LIMIT = { selector: 400, text: 200, name: 120, classes: 5 };
  const clean = (text, max) => {
    const line = String(text ?? "").replace(/\s+/g, " ").trim();
    return line.length > max ? `${line.slice(0, max - 1)}…` : line;
  };
  /** The page's own name for an element, when only this one has it: its data-testid, else its id. */
  const anchorOf = (node) => {
    const testId = node.getAttribute("data-testid");
    // React's and MUI's generated ids change from one render to the next.
    const id = /^$|[:«»]|^_r|^(mui|radix)-|\d{4,}/.test(node.id) ? null : node.id;
    return [testId && `[data-testid="${CSS.escape(testId)}"]`, id && `#${CSS.escape(id)}`]
      .find((selector) => selector && document.querySelectorAll(selector).length === 1);
  };
  /** A selector that finds the element again: from the nearest named one above it (or itself), down by tags. */
  const selectorOf = (element) => {
    const steps = [];
    for (let node = element; node !== null; node = node.parentElement) {
      const anchor = anchorOf(node);
      const tag = CSS.escape(node.localName);
      if (anchor || node === document.body || node === document.documentElement) {
        steps.unshift(anchor ?? tag);
        break;
      }
      const alike = [...(node.parentElement?.children ?? [])].filter((other) => other.localName === node.localName);
      steps.unshift(alike.length > 1 ? `${tag}:nth-of-type(${alike.indexOf(node) + 1})` : tag);
    }
    return steps.join(" > ");
  };
  /** The nearest named element around it, when its selector doesn't say it already (an icon in a button). */
  const insideOf = (element) => {
    if (!anchorOf(element)) return "";
    for (let node = element.parentElement; node !== null; node = node.parentElement) if (anchorOf(node)) return anchorOf(node);
    return "";
  };
  const roleOf = (element) => {
    const tag = element.localName;
    const input = { checkbox: "checkbox", radio: "radio", range: "slider", button: "button", submit: "button", search: "searchbox" };
    return element.getAttribute("role")
      ?? { button: "button", img: "img", svg: "img", select: "combobox", textarea: "textbox", nav: "navigation", main: "main", header: "banner", footer: "contentinfo", table: "table", ul: "list", ol: "list", li: "listitem", dialog: "dialog" }[tag]
      ?? (/^h[1-6]$/.test(tag) ? "heading" : tag === "a" && element.hasAttribute("href") ? "link" : tag === "input" ? input[element.type] ?? "textbox" : "");
  };
  /**
   * Its visible text, never what someone typed: a field's value is no part of `innerText`, but what is typed in an
   * editable element (`contenteditable`, as a code editor's) is, so nothing is read in one, and it is left out of what is
   * around it.
   */
  const textOf = (element) => {
    for (let node = element; node !== null; node = node.parentElement) if (node.isContentEditable) return "";
    const editable = [...element.querySelectorAll("[contenteditable]")].filter((node) => node.isContentEditable);
    const read = (node) => {
      if (node.nodeType === Node.TEXT_NODE) return node.data;
      if (node.nodeType !== Node.ELEMENT_NODE || node.isContentEditable) return "";
      // `innerText` leaves out what is hidden inside an element, but not a hidden element asked for its own.
      if (node !== element && getComputedStyle(node).display === "none") return "";
      if (!editable.some((one) => node.contains(one))) return node.innerText ?? node.textContent;
      return [...node.childNodes].map(read).join(" ");
    };
    return read(element);
  };
  const describe = (element) => {
    const box = element.getBoundingClientRect();
    const label = ["aria-label", "alt", "placeholder", "title"].map((name) => element.getAttribute(name)).find(Boolean);
    return {
      selector: clean(selectorOf(element), LIMIT.selector),
      inside: clean(insideOf(element), LIMIT.selector),
      tag: clean(element.localName, 40),
      role: clean(roleOf(element), 40),
      name: clean(label, LIMIT.name),
      text: clean(textOf(element), LIMIT.text),
      // Emotion's hashes (css-1ab2cd) name nothing in the code.
      classes: [...element.classList].filter((name) => !/^css-|^mui(ltr|rtl)-/.test(name)).slice(0, LIMIT.classes).map((name) => clean(name, 60)),
      width: Math.round(box.width),
      height: Math.round(box.height),
    };
  };

  return new Promise((resolve) => {
    const host = document.createElement("div");
    // In the top layer (`popover`), so it is over the page's own dialogs too.
    host.popover = "manual";
    host.style.cssText = "all: initial; position: fixed; inset: 0; width: 100%; height: 100%; z-index: 2147483647; cursor: crosshair;";
    const root = host.attachShadow({ mode: "closed" });
    const outline = document.createElement("div");
    outline.style.cssText = "position: fixed; box-sizing: border-box; border: 2px solid #fff; outline: 3px solid #1f5fbf; background: rgb(31 95 191 / .18); border-radius: 3px; pointer-events: none; display: none;";
    const hint = document.createElement("div");
    hint.setAttribute("role", "status");
    hint.dir = words.dir;
    hint.textContent = words.pickHint;
    hint.style.cssText = "position: fixed; top: 12px; left: 50%; transform: translateX(-50%); max-width: 90vw; padding: 8px 14px; border-radius: 8px; background: #111; color: #fff; border: 1px solid #fff; font: 14px/1.4 system-ui, sans-serif; pointer-events: none;";
    root.append(outline, hint);
    document.documentElement.append(host);
    host.showPopover?.();

    let current = null;
    const show = (element) => {
      if (element === null || element === undefined) return;
      current = element;
      const box = element.getBoundingClientRect();
      Object.assign(outline.style, { display: "block", left: `${box.left}px`, top: `${box.top}px`, width: `${box.width}px`, height: `${box.height}px` });
      // The words out of the pointer's way.
      const covered = box.top < 60;
      Object.assign(hint.style, { top: covered ? "auto" : "12px", bottom: covered ? "12px" : "auto" });
    };
    const under = (event) => {
      const element = document.elementsFromPoint(event.clientX, event.clientY).find((found) => found !== host) ?? null;
      return element?.ownerSVGElement ?? element;  // an icon, never one line of its drawing
    };
    const MOUSE = ["pointerdown", "mousedown", "pointerup", "mouseup", "click", "auxclick", "dblclick", "contextmenu", "pointermove", "mousemove", "wheel"];
    const finish = (picked) => {
      for (const type of MOUSE) window.removeEventListener(type, onMouse, true);
      window.removeEventListener("keydown", onKey, true);
      host.remove();
      delete globalThis.jswCancelChoice;
      delete globalThis.jswPressKey;
      resolve(picked);
    };
    const onMouse = (event) => {
      if (!event.isTrusted) return;
      event.stopImmediatePropagation();
      event.preventDefault();
      if (event.type === "wheel") {
        // The page under the overlay still scrolls, whichever of its parts does.
        let part = under(event);
        while (part !== null && !(part.scrollHeight > part.clientHeight && /auto|scroll/.test(getComputedStyle(part).overflowY))) part = part.parentElement;
        (part ?? document.scrollingElement)?.scrollBy(event.deltaX, event.deltaY);
      }
      if (event.type === "pointermove" || event.type === "wheel") show(under(event));
      if (event.type === "click" && event.button === 0) {
        const element = under(event);
        finish(element === null ? null : describe(element));
      }
    };
    /** Does what a key means here; false for one that means nothing. */
    const press = (key) => {
      const from = current ?? document.body;
      const to = {
        ArrowUp: from.parentElement,
        ArrowDown: from.firstElementChild,
        ArrowLeft: from.previousElementSibling,
        ArrowRight: from.nextElementSibling,
      };
      if (key === "Escape") finish(null);
      else if (key === "Enter") finish(current === null ? null : describe(current));
      else if (!Object.hasOwn(to, key)) return false;
      else if (to[key] !== host) show(to[key]);
      return true;
    };
    const onKey = (event) => {
      if (!event.isTrusted || !press(event.key)) return;
      event.stopImmediatePropagation();
      event.preventDefault();
    };
    for (const type of MOUSE) window.addEventListener(type, onMouse, { capture: true, passive: false });
    window.addEventListener("keydown", onKey, true);
    globalThis.jswCancelChoice = () => finish(null);
    globalThis.jswPressKey = press;
  });
}

/**
 * Lets the person drag a box over the dimmed page, held still meanwhile so it stays as it was captured. Resolves to the
 * box and the view it was dragged in, in CSS pixels; Enter takes the whole view; null when cancelled.
 */
export function chooseArea(words) {
  globalThis.jswCancelChoice?.();
  return new Promise((resolve) => {
    const host = document.createElement("div");
    host.popover = "manual";
    host.style.cssText = "all: initial; position: fixed; inset: 0; width: 100%; height: 100%; z-index: 2147483647; cursor: crosshair; overflow: hidden; touch-action: none; user-select: none;";
    const root = host.attachShadow({ mode: "closed" });
    const area = document.createElement("div");
    // Its shadow is what dims the page around it; with no box yet, the whole page.
    area.style.cssText = "position: fixed; left: 0; top: 0; width: 0; height: 0; box-shadow: 0 0 0 200vmax rgb(0 0 0 / .5); pointer-events: none;";
    const hint = document.createElement("div");
    hint.setAttribute("role", "status");
    hint.dir = words.dir;
    hint.textContent = words.areaHint;
    hint.style.cssText = "position: fixed; top: 12px; left: 50%; transform: translateX(-50%); max-width: 90vw; padding: 8px 14px; border-radius: 8px; background: #111; color: #fff; border: 1px solid #fff; font: 14px/1.4 system-ui, sans-serif; pointer-events: none;";
    root.append(area, hint);
    document.documentElement.append(host);
    host.showPopover?.();

    const view = () => ({ viewWidth: window.innerWidth, viewHeight: window.innerHeight });
    let start = null;
    const boxTo = (event) => {
      const [x, y] = [Math.max(0, Math.min(event.clientX, window.innerWidth)), Math.max(0, Math.min(event.clientY, window.innerHeight))];
      return { x: Math.min(start.x, x), y: Math.min(start.y, y), width: Math.abs(x - start.x), height: Math.abs(y - start.y) };
    };
    const TYPES = ["pointerdown", "mousedown", "pointermove", "mousemove", "pointerup", "mouseup", "click", "auxclick", "dblclick", "contextmenu", "wheel", "keydown"];
    const finish = (chosen) => {
      for (const type of TYPES) window.removeEventListener(type, onEvent, true);
      host.remove();
      delete globalThis.jswCancelChoice;
      delete globalThis.jswPressKey;
      resolve(chosen);
    };
    const press = (key) => {
      if (key === "Escape") finish(null);
      if (key === "Enter") finish({ x: 0, y: 0, width: window.innerWidth, height: window.innerHeight, ...view() });
    };
    let chosen = null;
    const onEvent = (event) => {
      if (!event.isTrusted) return;
      event.stopImmediatePropagation();
      event.preventDefault();
      if (event.type === "keydown") {
        press(event.key);
      } else if (event.type === "pointerdown" && event.button === 0) {
        start = { x: event.clientX, y: event.clientY };
        // Kept through a drag that leaves the window.
        host.setPointerCapture?.(event.pointerId);
        hint.style.display = "none";
      } else if (event.type === "pointermove" && start !== null) {
        const box = boxTo(event);
        Object.assign(area.style, { left: `${box.x}px`, top: `${box.y}px`, width: `${box.width}px`, height: `${box.height}px`, outline: "2px solid #fff" });
      } else if (event.type === "pointerup" && start !== null) {
        const box = boxTo(event);
        start = null;
        // A click, or a slip of the hand, is no area: the choice goes on.
        if (box.width >= 4 && box.height >= 4) chosen = { ...box, ...view() };
        else hint.style.display = "block";
        // After the mouseup and click that follow, so the page gets neither.
        if (chosen !== null) setTimeout(() => finish(chosen), 0);
      }
    };
    for (const type of TYPES) window.addEventListener(type, onEvent, { capture: true, passive: false });
    globalThis.jswCancelChoice = () => finish(null);
    globalThis.jswPressKey = press;
  });
}

/**
 * The React components an element is drawn by, the outermost first, the nearest four: in a dev build of React 19 the
 * code's own, each with its file (`Header (/src/views/main/Layout.tsx)`), libraries left out; else the components'
 * names, whoever's they are. Run in the page's own world, so its answer is the page's words; [] for a page without
 * React, or a minified build.
 */
export function componentNames(selector) {
  try {
    const element = document.querySelector(selector);
    const key = Object.keys(element ?? {}).find((name) => name.startsWith("__reactFiber$"));
    const [files, names] = [[], []];
    const add = (list, item) => {
      if (list.length < 4 && !list.includes(item)) list.unshift(item);
    };
    for (let fiber = key && element[key]; fiber && files.length < 4; fiber = fiber.return) {
      const written = String(fiber._debugStack?.stack ?? "").split("\n")
        .map((frame) => /^\s*at (?:Object\.)?([A-Z]\w*) \(https?:\/\/[^/]+(\/[^?:)]+)/.exec(frame))
        .find((frame) => frame && !frame[2].includes("/node_modules/"));
      if (written) add(files, `${written[1]} (${written[2]})`);
      const type = fiber.type?.render ?? fiber.type?.type ?? fiber.type;
      const name = fiber.type?.displayName ?? type?.displayName ?? type?.name;
      if (typeof name === "string" && /^[A-Z]\w{2,59}$/.test(name) && !/Root$|^Emotion|^Styled|Provider$/.test(name)) add(names, name);
    }
    return files.length > 0 ? files : names;
  } catch {
    return [];
  }
}
