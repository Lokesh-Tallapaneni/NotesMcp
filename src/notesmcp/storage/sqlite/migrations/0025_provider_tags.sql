-- Migration 0025: who owns an item-tag link.
--
-- origin: 'user' for a tag added here, otherwise the source whose label the link mirrors. A sync
--   makes the provider's labels the item's provider-owned tags, so a label removed upstream is
--   unlinked here, while tags the user added stay.

ALTER TABLE item_tags ADD COLUMN origin TEXT NOT NULL DEFAULT 'user';
