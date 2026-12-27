package app.notesmcp.android.data.local

import android.content.Context
import androidx.room.Database
import androidx.room.Room
import androidx.room.RoomDatabase
import androidx.room.migration.Migration
import androidx.sqlite.db.SupportSQLiteDatabase

/** Every migration in order; the app and the migration tests use this one list. */
val ALL_MIGRATIONS: List<Migration>
    get() = listOf(
        MIGRATION_1_2,
        MIGRATION_2_3,
        MIGRATION_3_4,
        MIGRATION_4_5,
        MIGRATION_5_6,
        MIGRATION_6_7,
        MIGRATION_7_8,
        MIGRATION_8_9,
        MIGRATION_9_10
    )

/** Version 10 keeps each item's short id (#123), which rows and the item page show. */
val MIGRATION_9_10 = object : Migration(9, 10) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `items` ADD COLUMN `ref` TEXT")
    }
}

/** Version 9 keeps the sidebar's projects (starred, else the busiest), which the Menu lists under Projects. */
val MIGRATION_8_9 = object : Migration(8, 9) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `nav_counts` ADD COLUMN `projects` TEXT")
    }
}

/** Version 8 keeps which of Review, Agents and Records hold something, so a new workspace's Menu leaves them out. */
val MIGRATION_7_8 = object : Migration(7, 8) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `nav_counts` ADD COLUMN `pagesInUse` TEXT")
    }
}

/** Version 7 keeps the number of agents' messages waiting for approval, which the Agents entry badges like the web. */
val MIGRATION_6_7 = object : Migration(6, 7) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `nav_counts` ADD COLUMN `agents` INTEGER NOT NULL DEFAULT 0")
    }
}

/** Version 6 keeps the number of agent changes waiting for review, which the Menu entry badges like the web. */
val MIGRATION_5_6 = object : Migration(5, 6) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `nav_counts` ADD COLUMN `review` INTEGER NOT NULL DEFAULT 0")
    }
}

/** Version 5 keeps a local task's assignee (free text) for the Tasks rows and "Assigned to me". */
val MIGRATION_4_5 = object : Migration(4, 5) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `items` ADD COLUMN `assignee` TEXT")
    }
}

/** Version 4 remembers which tasks are assigned to the signed-in person, for the "Assigned to me" filter. */
val MIGRATION_3_4 = object : Migration(3, 4) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL("ALTER TABLE `items` ADD COLUMN `assignedToMe` INTEGER NOT NULL DEFAULT 0")
    }
}

/** Version 3 adds the outbox for creates made offline. Nothing existing changes. */
val MIGRATION_2_3 = object : Migration(2, 3) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS `outbox` (`id` INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL, " +
                "`type` TEXT NOT NULL, `payload` TEXT NOT NULL, `idempotencyKey` TEXT NOT NULL, " +
                "`state` TEXT NOT NULL, `attempts` INTEGER NOT NULL, `nextAttemptAt` INTEGER, `lastError` TEXT, " +
                "`firstSentAt` INTEGER, `serverId` TEXT, `localRef` TEXT NOT NULL, `followUps` TEXT NOT NULL, " +
                "`createdAt` INTEGER NOT NULL)"
        )
    }
}

/** Version 2 adds the snapshot cache for the read-only screens. Nothing existing changes. */
val MIGRATION_1_2 = object : Migration(1, 2) {
    override fun migrate(db: SupportSQLiteDatabase) {
        db.execSQL(
            "CREATE TABLE IF NOT EXISTS `snapshots` (`cacheKey` TEXT NOT NULL, `json` TEXT NOT NULL, " +
                "`fetchedAt` INTEGER NOT NULL, PRIMARY KEY(`cacheKey`))"
        )
    }
}

@Database(
    entities = [
        ItemEntity::class,
        ItemStatusEntity::class,
        ItemTagEntity::class,
        ScopeMemberEntity::class,
        NavCountsEntity::class,
        SyncStateEntity::class,
        SnapshotEntity::class,
        OutboxEntity::class
    ],
    version = 10,
    exportSchema = true
)
abstract class AppDatabase : RoomDatabase() {
    abstract fun itemDao(): ItemDao

    abstract fun navCountsDao(): NavCountsDao

    abstract fun syncStateDao(): SyncStateDao

    abstract fun snapshotDao(): SnapshotDao

    abstract fun outboxDao(): OutboxDao

    /** Empties every table, and the write-ahead log, which otherwise keeps the old rows on the phone. Blocks. */
    fun wipe() {
        clearAllTables()
        openHelper.writableDatabase.query("PRAGMA wal_checkpoint(TRUNCATE)").use { it.moveToFirst() }
    }

    companion object {
        fun open(context: Context, name: String): AppDatabase =
            Room.databaseBuilder(context, AppDatabase::class.java, name)
                .apply { ALL_MIGRATIONS.forEach { addMigrations(it) } }
                .build()
    }
}
