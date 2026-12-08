package org.junit;

import java.util.Objects;

public class Assert {

	public static void assertEquals(long expected, long actual) {
		assertEquals(null, (Object)expected, (Object)actual);
	}

	public static void assertEquals(Object expected, Object actual) {
		assertEquals(null, expected, actual);
	}

	public static void assertEquals(
		String message, Object expected, Object actual) {

		if (!Objects.equals(expected, actual)) {
			fail(
				_prefix(message) + "expected:<" + expected + "> but was:<" +
					actual + ">");
		}
	}

	public static void assertFalse(boolean condition) {
		assertFalse(null, condition);
	}

	public static void assertFalse(String message, boolean condition) {
		assertTrue(message, !condition);
	}

	public static void assertNotEquals(Object unexpected, Object actual) {
		if (Objects.equals(unexpected, actual)) {
			fail("Values should be different. Actual: " + actual);
		}
	}

	public static void assertNotNull(Object object) {
		assertNotNull(null, object);
	}

	public static void assertNotNull(String message, Object object) {
		assertTrue(message, object != null);
	}

	public static void assertNull(Object object) {
		if (object != null) {
			fail("expected null, but was:<" + object + ">");
		}
	}

	public static void assertTrue(boolean condition) {
		assertTrue(null, condition);
	}

	public static void assertTrue(String message, boolean condition) {
		if (!condition) {
			fail(message);
		}
	}

	public static void fail(String message) {
		throw new AssertionError(message);
	}

	private static String _prefix(String message) {
		if (message == null) {
			return "";
		}

		return message + " ";
	}

}
