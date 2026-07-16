import { useEffect, useRef, useState, type ReactNode } from "react";
import { Loader2, Plus } from "lucide-react";
import { cn } from "@/lib/utils";
import { addStoredItem, loadStoredItems, type StoredItem } from "@/lib/local-items";

type CreateItemButtonProps = {
  storageKey: string;
  itemLabel: string;
  placeholder?: string;
  className?: string;
  buttonLabel?: string;
  children?: ReactNode;
  onCreated?: (item: StoredItem) => void;
};

export function CreateItemButton({
  storageKey,
  itemLabel,
  placeholder,
  className,
  buttonLabel,
  children,
  onCreated,
}: CreateItemButtonProps) {
  const [open, setOpen] = useState(false);
  const [name, setName] = useState("");
  const [saving, setSaving] = useState(false);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (open) {
      setName("");
      window.setTimeout(() => inputRef.current?.focus(), 0);
    }
  }, [open]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = name.trim();
    if (!trimmed) return;
    setSaving(true);
    const item = addStoredItem(storageKey, trimmed);
    setSaving(false);
    setOpen(false);
    onCreated?.(item);
  }

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className={cn(
          "flex items-center gap-1.5 rounded-md bg-primary px-3.5 py-2 text-sm text-primary-foreground hover:opacity-90",
          className,
        )}
      >
        {children ?? (
          <>
            <Plus className="h-4 w-4" /> {buttonLabel ?? `New ${itemLabel.toLowerCase()}`}
          </>
        )}
      </button>

      {open && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 px-4">
          <div
            className="absolute inset-0"
            onClick={() => !saving && setOpen(false)}
            aria-hidden
          />
          <form
            onSubmit={handleSubmit}
            className="relative z-10 w-full max-w-md rounded-xl border border-border bg-card p-5 shadow-elegant"
          >
            <h2 className="font-display text-lg text-foreground">Create {itemLabel.toLowerCase()}</h2>
            <p className="mt-1 text-sm text-muted-foreground">
              Saved locally until backend sync is configured.
            </p>
            <input
              ref={inputRef}
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={placeholder ?? `${itemLabel} name`}
              className="mt-4 w-full rounded-md border border-border bg-background px-3 py-2 text-sm focus:border-gold/60 focus:outline-none"
              required
            />
            <div className="mt-5 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setOpen(false)}
                disabled={saving}
                className="rounded-md border border-border px-3 py-1.5 text-sm text-muted-foreground hover:bg-accent"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving || !name.trim()}
                className="flex items-center gap-1.5 rounded-md bg-primary px-3 py-1.5 text-sm text-primary-foreground hover:opacity-90 disabled:opacity-50"
              >
                {saving ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : null}
                Create
              </button>
            </div>
          </form>
        </div>
      )}
    </>
  );
}

export function useStoredItems(key: string) {
  const [items, setItems] = useState<StoredItem[]>(() => loadStoredItems(key));
  const refresh = () => setItems(loadStoredItems(key));
  return { items, refresh };
}
