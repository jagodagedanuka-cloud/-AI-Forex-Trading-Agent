package com.smarttrading.aiforexagent.data

import android.content.Context
import androidx.room.*

/** Local cache so the Signal Center / journal stay readable when the backend is unreachable. */
@Entity(tableName = "signals")
data class SignalEntity(
    @PrimaryKey val id: String,
    val symbol: String,
    val direction: String,
    val status: String,
    val payload: String,
    val updatedAt: Long
)

@Dao
interface SignalDao {
    @Query("SELECT * FROM signals ORDER BY updatedAt DESC LIMIT 200")
    suspend fun all(): List<SignalEntity>
    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(items: List<SignalEntity>)
}

@Database(entities = [SignalEntity::class], version = 1, exportSchema = false)
abstract class AppDb : RoomDatabase() {
    abstract fun signals(): SignalDao
    companion object {
        @Volatile private var inst: AppDb? = null
        fun get(c: Context): AppDb = inst ?: synchronized(this) {
            inst ?: Room.databaseBuilder(c.applicationContext, AppDb::class.java, "afa.db").build().also { inst = it }
        }
    }
}
