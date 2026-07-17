-- Pin and archive support for chat sessions (sidebar pin toggle + 3-dot menu).
ALTER TABLE public.research_sessions
    ADD COLUMN pinned boolean NOT NULL DEFAULT false;

ALTER TABLE public.research_sessions
    ADD COLUMN archived boolean NOT NULL DEFAULT false;
