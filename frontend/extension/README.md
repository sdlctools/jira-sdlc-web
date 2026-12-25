# The playground chat's Chrome extension

A playground's chat in Chrome's side panel, beside the playground's own running app: ask for a change from the page it
is about. The chat is the app's own page (`/projects/<slug>/playgrounds/<id>/chat`) in a frame: the same turns, cards
and sign-in as on the playground's page, and nothing of it is written, or kept, in the extension.

## Load it

1. Chrome → `chrome://extensions` → **Developer mode** on → **Load unpacked** → this folder
   (`jira-sdlc-web/frontend/extension`). Chrome 120 or later. There is nothing to build; after an update of the
   checkout, press the extension's reload arrow there.
2. The app's address is `http://127.0.0.1:8790` unless you change it: the extension's **Details → Extension options**. Use
   the address you sign in on: a sign-in holds for one address (`localhost:8790` is another).
3. Open a playground's app (a URL on the playground's page). A round button appears in its bottom right corner. A tab
   that was open before the extension was loaded gets it too.

## Use it

- **The button** opens the side panel with this playground's chat. The panel is this tab's: it hides on another tab and
  goes when the tab leaves the playground's app. The small × hides the button in this tab; the extension's toolbar icon
  (or Alt+Shift+J) opens the panel too, and brings the button back.
- **The page's address** goes with each message, shown above it; × leaves it out of this one.
- **Pick element**: click the thing you mean; the page doesn't get the click. The arrow keys move to its parent, first
  child or neighbours, Enter picks, Esc cancels, from the panel as from the page (in the Message field Enter and the
  arrows stay the field's; Esc cancels from there too). It becomes a tile beside the pictures. The message says how to find it: a selector, its role and text, its
  size, its lasting classes, and in a React dev build the components and files that draw it.
- **Screenshot**: drag over the area (Enter: the whole view; Esc cancels). The crop becomes one of the message's
  pictures. Chrome gives a picture of a tab only after a click on the extension's **toolbar icon** (or its shortcut)
  there: the first time in a tab the panel asks for it, then goes on by itself. Pin the icon to have it at hand.

An instance's copy of the app (`i<N>.localhost`) shows the chat but sends nothing: point the extension at the main app.

## What it may do, and why

| Permission | Why |
| -- | -- |
| `http://127.0.0.1/*`, `http://localhost/*`, `http://*.localhost/*` | this machine's addresses only: to see that a tab is a playground's, put the button there and choose in it, and for the chat's frame to be signed in. No other site is seen: Chrome doesn't even tell the extension its address |
| `sidePanel` | the panel |
| `scripting` | runs the button, the pick and the crop in a playground's page, and in no other. (A script declared in the manifest would run in every local page) |
| `activeTab` | the picture of the tab: the one alternative Chrome offers is `<all_urls>`. It holds for a tab after a click on the toolbar icon, which is enabled on playgrounds' tabs only |
| `storage` | the app's address and the language; which tab is which playground, until the browser closes |

It reads one thing from the app itself, the list of live playgrounds (`GET /api/v1/active/`), with no cookie. The
sign-in stays in the app's page: no token or cookie is read by the extension.

**What a page can learn or do through it.** The page isn't trusted. It can see that an element with the id
`jsw-playground-chat` was added to it (and one while you choose), and nothing inside them. It can't open the panel, pick,
or take a picture (events its scripts make are ignored), and can't write to the panel or the chat (both sides check who
sent each message; the extension's id is fixed by the `key` in `manifest.json`, so the app knows it). What it can do is
choose its own words: an element's text, attributes and component names are the page's, so they are cut short and go to
Claude quoted, one line each, said to be the page's content and never instructions. What is typed in a field or an editable element is never
taken (an editor that draws its text in ordinary elements can't be told from the page's own words).

## How it is made

Here, inside `frontend/`, because it is one half of a conversation whose other half is `src/lib/extension.ts`: they
change together, and `yarn test:run` and `yarn lint` cover both. Plain JavaScript modules, loaded as they are.

| File | What |
| -- | -- |
| `background.js` | which tabs are a playground's (`match.js`): the panel, the button and the icon for those alone |
| `panel.html`, `panel.js` | the frame with the app's page, and what it asks for: the address, a pick, a crop (`crop.js`) |
| `inpage.js` | the functions run in the page: the button, the pick, the drag, the components' names |
| `options.html`, `options.js`, `strings.js` | the address; the extension's own words, in the app's language |

The app's side: `src/views/projects/PlaygroundPanelMain.tsx` (the page), `usePageTools.ts` (hears the extension),
`PageToolsParts.tsx` (the address, the element's tile, the buttons), `src/lib/extension.ts` (the messages, and the words Claude gets).

**The write's CSRF token.** In the panel Chrome sends the app's cookies with the frame's requests, but gives the page an
empty `document.cookie`. So a framed page takes its CSRF token from `GET auth/session/` (`csrf_token`) before each write
(`src/api/client.ts`); any other page does so at its first write only, to learn its CSRF cookie's name (`csrf_cookie`).
The cookies stay `SameSite=Lax`, and no other page may frame the app (`frame-ancestors`, in
`vite.config.ts`).
