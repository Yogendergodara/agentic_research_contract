import { Link } from "@tanstack/react-router";
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
  DialogDescription,
  DialogFooter,
} from "@/components/ui/dialog";
import { GUEST_QUERY_LIMIT } from "@/lib/guest-limit";

interface LoginPromptModalProps {
  open: boolean;
  onClose: () => void;
}

export function LoginPromptModal({ open, onClose }: LoginPromptModalProps) {
  return (
    <Dialog open={open} onOpenChange={(o) => { if (!o) onClose(); }}>
      <DialogContent className="max-w-md">
        <DialogHeader>
          <DialogTitle className="font-display text-xl">
            You&apos;ve used your {GUEST_QUERY_LIMIT} free queries
          </DialogTitle>
          <DialogDescription className="mt-2 text-sm leading-relaxed">
            Create a free account to continue your research, save sessions, and
            access citation tools. No credit card required.
          </DialogDescription>
        </DialogHeader>

        <DialogFooter className="mt-2 gap-2 sm:gap-0">
          <Link
            to="/login"
            search={{ mode: "login" } as never}
            className="inline-flex items-center justify-center rounded-md border border-border bg-card px-4 py-2 text-sm font-medium text-foreground transition-colors hover:bg-accent"
            onClick={onClose}
          >
            Log in
          </Link>
          <Link
            to="/login"
            search={{ mode: "register" } as never}
            className="inline-flex items-center justify-center rounded-md bg-gold px-4 py-2 text-sm font-semibold text-white transition-opacity hover:opacity-90"
            onClick={onClose}
          >
            Create free account
          </Link>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
