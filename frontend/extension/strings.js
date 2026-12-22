/** The extension's own few words. Its language is the app's: the chat's page says which each time it opens. */

const STRINGS = {
  en: {
    dir: "ltr",
    open: "Open this playground's chat",
    dismiss: "Hide this button",
    pickHint: "Click the element you mean. Arrow keys move, Enter picks, Esc cancels.",
    areaHint: "Drag over the area. Enter takes the whole view, Esc cancels.",
    loading: "Opening the chat…",
    noPlayground: "This tab isn't a running playground's app. Open a playground's app from its page, then open the chat there.",
    noApp: "jira-sdlc web doesn't answer at {app}. Start it (./stack start), or correct its address in the settings.",
    noChat: "{app} answers, but not with a playground's chat. Update jira-sdlc web, or correct its address in the settings.",
    retry: "Try again",
    settings: "Settings",
    address: "jira-sdlc web's address",
    addressHelp: "An address on this computer: 127.0.0.1, localhost or a name ending in .localhost. A sign-in holds for one address, so use the one you sign in on.",
    save: "Save",
    saved: "Saved.",
    notLocal: "Only an http address on this computer can be used.",
  },
  he: {
    dir: "rtl",
    open: "פתיחת השיחה של מגרש המשחקים הזה",
    dismiss: "הסתרת הכפתור",
    pickHint: "לחצו על הרכיב הרצוי. מקשי החיצים מזיזים, Enter בוחר, Esc מבטל.",
    areaHint: "גררו מעל האזור. Enter מצלם את כל התצוגה, Esc מבטל.",
    loading: "פותח את השיחה…",
    noPlayground: "הכרטיסייה הזו אינה אפליקציה פעילה של מגרש משחקים. פתחו אפליקציה כזו מהדף של מגרש המשחקים, ומשם את השיחה.",
    noApp: "jira-sdlc web לא עונה בכתובת {app}. הפעילו אותו (./stack start), או תקנו את הכתובת בהגדרות.",
    noChat: "יש תשובה מ-{app}, אבל לא שיחה של מגרש משחקים. עדכנו את jira-sdlc web, או תקנו את הכתובת בהגדרות.",
    retry: "ניסיון נוסף",
    settings: "הגדרות",
    address: "הכתובת של jira-sdlc web",
    addressHelp: "כתובת במחשב הזה: 127.0.0.1, localhost או שם שמסתיים ב-.localhost. כניסה תקפה לכתובת אחת, ולכן השתמשו בזו שנכנסתם בה.",
    save: "שמירה",
    saved: "נשמר.",
    notLocal: "אפשר להשתמש רק בכתובת http במחשב הזה.",
  },
};

export const stringsOf = (language) => STRINGS[language] ?? STRINGS.en;

/** The words in the language the app was last seen in, else the browser's. */
export async function currentStrings() {
  const { language } = await chrome.storage.local.get("language");
  return stringsOf(language ?? chrome.i18n.getUILanguage().split("-")[0]);
}
