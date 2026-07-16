import { useState, useEffect } from "react";
import { TriangleAlert, Loader2 } from "lucide-react";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";

interface DeleteConfirmDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  /** Name shown in the warning — e.g. "NDA Agreement.pdf" or "Confluence connector" */
  itemName: string;
  /** Optional extra context shown below the item name */
  description?: string;
  onConfirm: () => void | Promise<void>;
  loading?: boolean;
}

export function DeleteConfirmDialog({
  open,
  onOpenChange,
  itemName,
  description,
  onConfirm,
  loading = false,
}: DeleteConfirmDialogProps) {
  const [typed, setTyped] = useState("");

  // Clear input whenever the dialog opens or closes
  useEffect(() => { if (!open) setTyped(""); }, [open]);

  async function handleConfirm() {
    if (typed !== "DELETE") return;
    await onConfirm();
    onOpenChange(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-red-500/10">
              <TriangleAlert className="h-4.5 w-4.5 text-red-500" />
            </div>
            <DialogTitle>Delete permanently?</DialogTitle>
          </div>
          <DialogDescription className="pt-1">
            <span className="font-medium text-foreground">{itemName}</span> will be permanently
            deleted and cannot be recovered.
            {description && <span className="mt-1 block">{description}</span>}
          </DialogDescription>
        </DialogHeader>

        <div className="space-y-2">
          <p className="text-[12px] text-muted-foreground">
            Type <span className="font-mono font-semibold tracking-widest text-foreground">DELETE</span> to confirm.
          </p>
          <input
            autoFocus
            value={typed}
            onChange={(e) => setTyped(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter") void handleConfirm(); }}
            placeholder="DELETE"
            className="w-full rounded-md border border-border bg-background px-3 py-2 text-sm outline-none focus:border-red-500 focus:ring-1 focus:ring-red-500"
          />
        </div>

        <DialogFooter>
          <button
            onClick={() => onOpenChange(false)}
            disabled={loading}
            className="rounded-md border border-border bg-background px-4 py-2 text-sm hover:bg-accent disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            onClick={() => void handleConfirm()}
            disabled={typed !== "DELETE" || loading}
            className="flex items-center gap-2 rounded-md bg-red-600 px-4 py-2 text-sm font-medium text-white hover:bg-red-700 disabled:cursor-not-allowed disabled:opacity-40"
          >
            {loading && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
            Delete
          </button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
