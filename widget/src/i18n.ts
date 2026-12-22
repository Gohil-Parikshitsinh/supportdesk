export type Lang = 'en' | 'hi'

export interface Strings {
  bubbleLabel: string
  panelTitle: string
  inputPlaceholder: string
  send: string
  connecting: string
  connected: string
  disconnected: string
  poweredBy: string
  handingOff: string
  close: string
  empty: string
}

const EN: Strings = {
  bubbleLabel: 'Chat with us',
  panelTitle: 'Chat with us',
  inputPlaceholder: 'Type a message...',
  send: 'Send',
  connecting: 'Connecting...',
  connected: 'Online',
  disconnected: 'Disconnected',
  poweredBy: 'Powered by SupportDesk',
  handingOff: "Connecting you to a human...",
  close: 'Close chat',
  empty: 'Say hello to get started.',
}

const HI: Strings = {
  bubbleLabel: 'हमसे चैट करें',
  panelTitle: 'हमसे चैट करें',
  inputPlaceholder: 'संदेश लिखें...',
  send: 'भेजें',
  connecting: 'कनेक्ट हो रहा है...',
  connected: 'ऑनलाइन',
  disconnected: 'डिस्कनेक्ट',
  poweredBy: 'SupportDesk द्वारा संचालित',
  handingOff: 'आपको एक सहायक से जोड़ा जा रहा है...',
  close: 'चैट बंद करें',
  empty: 'शुरू करने के लिए नमस्ते कहें।',
}

export function getStrings(lang: Lang): Strings {
  return lang === 'hi' ? HI : EN
}
