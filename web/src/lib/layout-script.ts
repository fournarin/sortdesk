// Kept apart from layout.tsx because the root layout (a server component) inlines this string.
export const CHAT_MIN = 300
export const CHAT_MAX = 640
export const KEYS = { chat: "sortdesk.chat", chatWidth: "sortdesk.chat-width" }

// Runs before the page paints. A first visit on a screen under 1280 px starts without the chat,
// because the panel open would leave the desk too narrow for its floor plan.
export const layoutScript = `(function(){try{var d=document.documentElement,s=localStorage;
var c=s.getItem("${KEYS.chat}")||(innerWidth<1280?"closed":"open");
var x=parseInt(s.getItem("${KEYS.chatWidth}"),10);
d.dataset.chat=c;
if(x>=${CHAT_MIN}&&x<=${CHAT_MAX})d.style.setProperty("--chat-size",x+"px")}catch(e){}})()`
