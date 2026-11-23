package demo

import kotlin.math.max

/** A bounded cache. */
class Cache<T>(private val limit: Int) : Base() {
    private val store = HashMap<String, T>()
    var hits: Int = 0
        get() = field + 1
        private set(v) {
            field = v
            log(v)
        }

    init {
        println("created")
        println(limit)
    }

    constructor(a: Int, b: Int) : this(a) {
        println(b)
        println(a)
    }

    /** Look up a key. */
    fun get(key: String): T? {
        hits += 1
        return store[key]
    }

    private fun evict() {
        store.clear()
    }

    fun twice(n: Int) = n * 2

    fun big(n: Int) =
        listOf(n, n)
            .map { it + 1 }

    companion object {
        fun create(): Cache<String> {
            val c = Cache<String>(3)
            return c
        }
    }
}

interface Store {
    fun load(): String
    fun save(x: String) {
        println(x)
        println(x)
    }
}

object Registry {
    val items = mutableListOf<String>()
}

private fun hidden() {
    println("h")
    println("i")
}

fun top(x: Int): Int {
    val y = x + 1
    val z = y * 2
    return z
}

private class Secret

typealias Handler = (String) -> Unit