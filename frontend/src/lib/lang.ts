// Text direction and script detection. The UI itself is English; answers can be English, Hinglish (Hindi in Roman letters) or Arabic.
// Arabic (and Hebrew, Persian, Urdu) letters make a text right-to-left; everything else, including Hinglish, stays left-to-right.

const RTL = /[֐-׿؀-ۿݐ-ݿࢠ-ࣿיִ-﷿ﹰ-﻿]/g;
const LTR = /[A-Za-zÀ-ɏऀ-ॿ]/g;

export type Dir = "ltr" | "rtl";

/** "rtl" when right-to-left letters outnumber left-to-right letters (figures, punctuation and markers like [1] are ignored). */
export function textDir(text: string): Dir {
  const rtl = (text.match(RTL) ?? []).length;
  if (rtl === 0) return "ltr";
  return rtl >= (text.match(LTR) ?? []).length ? "rtl" : "ltr";
}

export type Script = "english" | "hinglish" | "arabic" | "hindi";

const HINGLISH_WORDS = /\b(kya|kitna|kitni|kitne|hai|hain|hoga|hogi|mera|meri|mujhe|aap|nahi|nahin|kaise|kab|kaun|lagta|lagti|karna|kar|sakta|sakte|batao|bataiye|mein|ka|ki|ke|se|ko|aur|ya|toh|bhi|liye|wala|wali)\b/gi;

/** A light guess used only for the small language hint on a message. Not used for any decision. */
export function script(text: string): Script {
  if (textDir(text) === "rtl") return "arabic";
  if (/[ऀ-ॿ]/.test(text)) return "hindi";
  return (text.match(HINGLISH_WORDS) ?? []).length >= 2 ? "hinglish" : "english";
}
