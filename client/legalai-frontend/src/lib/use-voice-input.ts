import { useCallback, useEffect, useRef, useState } from "react";

// The Web Speech API types are not in TypeScript's DOM lib — declare the
// minimal surface we use.
interface SpeechRecognitionResultLike {
  transcript?: string;
  isFinal?: boolean;
}
interface SpeechRecognitionEventLike {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResultLike & ArrayLike<SpeechRecognitionResultLike>>;
}
interface SpeechRecognitionErrorEventLike {
  error?: string;
}
interface SpeechRecognitionLike {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
}
type SpeechRecognitionCtor = new () => SpeechRecognitionLike;

function getSpeechRecognition(): SpeechRecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as Window & {
    SpeechRecognition?: SpeechRecognitionCtor;
    webkitSpeechRecognition?: SpeechRecognitionCtor;
  };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

function errorMessage(code: string | undefined): string {
  switch (code) {
    case "not-allowed":
    case "service-not-allowed":
      // Chrome auto-blocks the microphone on insecure (http://) origins other
      // than localhost — the most common cause when the app is served over LAN.
      return window.isSecureContext
        ? "Microphone access was denied. Allow it in your browser's site settings."
        : "Voice input needs a secure connection. Open the app via https:// or localhost.";
    case "no-speech":
      return "No speech detected. Try again.";
    case "audio-capture":
      return "No microphone found. Check your audio devices.";
    case "network":
      return "Speech service unreachable. Check your internet connection.";
    default:
      return "Voice input failed. Try again.";
  }
}

export function useVoiceInput(onResult: (text: string) => void) {
  const [listening, setListening] = useState(false);
  const [interimTranscript, setInterimTranscript] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [supported] = useState(() => getSpeechRecognition() !== null);
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const onResultRef = useRef(onResult);
  onResultRef.current = onResult;

  const clearInterim = useCallback(() => setInterimTranscript(""), []);

  const stop = useCallback(() => {
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    setListening(false);
    setInterimTranscript("");
  }, []);

  const toggle = useCallback(() => {
    setError(null);
    const Ctor = getSpeechRecognition();
    if (!Ctor) {
      setError("Voice input is not supported in this browser. Try Chrome or Edge.");
      return;
    }

    if (listening) {
      stop();
      return;
    }

    const recognition = new Ctor();
    recognition.lang = "en-IN";
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;
    recognition.onresult = (event) => {
      let interim = "";
      let finalText = "";
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const result = event.results[i];
        const transcript = result?.[0]?.transcript?.trim() ?? "";
        if (!transcript) continue;
        if (result.isFinal) {
          finalText = finalText ? `${finalText} ${transcript}` : transcript;
        } else {
          interim = interim ? `${interim} ${transcript}` : transcript;
        }
      }
      setInterimTranscript(interim);
      if (finalText) {
        onResultRef.current(finalText);
        setInterimTranscript("");
      }
    };
    recognition.onerror = (event) => {
      setError(errorMessage(event.error));
      recognitionRef.current = null;
      setListening(false);
      setInterimTranscript("");
    };
    recognition.onend = () => {
      recognitionRef.current = null;
      setListening(false);
      setInterimTranscript("");
    };

    recognitionRef.current = recognition;
    setListening(true);
    setInterimTranscript("");
    try {
      recognition.start();
    } catch {
      setError("Could not start voice input. Try again.");
      recognitionRef.current = null;
      setListening(false);
      setInterimTranscript("");
    }
  }, [listening, stop]);

  const clearError = useCallback(() => setError(null), []);

  useEffect(() => () => stop(), [stop]);

  return {
    toggle,
    listening,
    interimTranscript,
    supported,
    error,
    clearError,
    clearInterim,
  };
}
