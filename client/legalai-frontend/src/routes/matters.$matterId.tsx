import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { Briefcase } from "lucide-react";

export const Route = createFileRoute("/matters/$matterId")({
  loader: () => { throw notFound(); },
  head: () => ({ meta: [{ title: "Matter — Nyaya AI" }] }),
  notFoundComponent: () => (
    <div className="flex flex-col items-center justify-center p-16 text-center">
      <div className="grid h-12 w-12 place-items-center rounded-full bg-gold/10 ring-1 ring-gold/30">
        <Briefcase className="h-6 w-6 text-gold" />
      </div>
      <p className="mt-4 text-sm text-muted-foreground">Matter not found.</p>
      <Link to="/matters" className="mt-3 text-sm text-gold hover:underline">← Back to matters</Link>
    </div>
  ),
  component: () => null,
});
