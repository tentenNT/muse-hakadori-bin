CREATE TABLE `editions` (
	`id` text PRIMARY KEY NOT NULL,
	`content_hash` text NOT NULL,
	`date` text NOT NULL,
	`slot` text NOT NULL,
	`title` text NOT NULL,
	`status` text DEFAULT 'registering' NOT NULL,
	`created_at` integer NOT NULL,
	`published_at` integer
);
--> statement-breakpoint
CREATE TABLE `edition_items` (
	`id` integer PRIMARY KEY AUTOINCREMENT NOT NULL,
	`edition_id` text NOT NULL,
	`position` integer NOT NULL,
	`tag` text DEFAULT '' NOT NULL,
	`title` text NOT NULL,
	`source_name` text DEFAULT '' NOT NULL,
	`source_url` text NOT NULL,
	`published_at` text DEFAULT '' NOT NULL,
	`summary` text DEFAULT '' NOT NULL,
	`selection_reason` text DEFAULT '' NOT NULL
);
--> statement-breakpoint
CREATE UNIQUE INDEX `edition_items_edition_position_unique` ON `edition_items` (`edition_id`,`position`);
