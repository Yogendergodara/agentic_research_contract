let pendingFile: File | null = null;

export function setPendingAttach(file: File | null) {
  pendingFile = file;
}

export function takePendingAttach(): File | null {
  const file = pendingFile;
  pendingFile = null;
  return file;
}
