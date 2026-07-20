let pendingFile: File | null = null;
let pendingText: string | null = null;

export function setPendingAttach(file: File | null) {
  pendingFile = file;
}

export function takePendingAttach(): File | null {
  const file = pendingFile;
  pendingFile = null;
  return file;
}

export function setPendingTextAttach(text: string | null) {
  pendingText = text;
}

export function takePendingTextAttach(): string | null {
  const text = pendingText;
  pendingText = null;
  return text;
}
