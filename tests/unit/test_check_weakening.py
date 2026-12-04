"""The changes of the fix rounds that make the checks less strict."""

from spyhop.application.check_weakening import is_test_file, weakenings

PATCH = """\
diff --git a/modules/foo/src/test/java/FooTest.java b/modules/foo/src/test/java/FooTest.java
index 1111111..2222222 100644
--- a/modules/foo/src/test/java/FooTest.java
+++ b/modules/foo/src/test/java/FooTest.java
@@ -10,3 +10,2 @@ public class FooTest {
-\t\tAssert.assertEquals(2, items.size());
-\t\tAssert.assertEquals("b", items.get(1));
+\t\tAssert.assertNotNull(items);
@@ -30,0 +30,1 @@ public class FooTest {
+\t@Ignore
diff --git a/modules/foo/src/main/java/Foo.java b/modules/foo/src/main/java/Foo.java
index 3333333..4444444 100644
--- a/modules/foo/src/main/java/Foo.java
+++ b/modules/foo/src/main/java/Foo.java
@@ -5 +5 @@ public class Foo {
-\t\tassert size > 0;
+\t\tassert size >= 0;
diff --git a/foo/source-formatter-suppressions.xml b/foo/source-formatter-suppressions.xml
new file mode 100644
index 0000000..5555555
--- /dev/null
+++ b/foo/source-formatter-suppressions.xml
@@ -0,0 +1 @@
+<suppressions />
"""


def test_the_weakenings_of_a_patch() -> None:
    assert weakenings(PATCH) == [
        "changes foo/source-formatter-suppressions.xml, which configures the checks",
        "removes 1 assertions from modules/foo/src/test/java/FooTest.java",
        "disables a test in modules/foo/src/test/java/FooTest.java",
    ]


def test_a_patch_that_keeps_the_assertions_weakens_nothing() -> None:
    patch = PATCH.split("diff --git a/modules/foo/src/main")[0].replace("+\t@Ignore\n", "")
    patch += '+\t\tAssert.assertEquals("b", items.get(1));\n'

    assert weakenings(patch) == []


def test_assertions_that_move_to_another_test_file_weaken_nothing() -> None:
    patch = """\
diff --git a/modules/foo/src/test/java/FooTest.java b/modules/foo/src/test/java/FooTest.java
deleted file mode 100644
--- a/modules/foo/src/test/java/FooTest.java
+++ /dev/null
@@ -1,2 +0,0 @@
-\t\tAssert.assertEquals(2, items.size());
-\t\tAssert.assertEquals("b", items.get(1));
diff --git a/modules/foo/src/test/java/FooImplTest.java b/modules/foo/src/test/java/FooImplTest.java
new file mode 100644
--- /dev/null
+++ b/modules/foo/src/test/java/FooImplTest.java
@@ -0,0 +1,2 @@
+\t\tAssert.assertEquals(2, items.size());
+\t\tAssert.assertEquals("b", items.get(1));
"""

    assert weakenings(patch) == []


def test_the_test_files() -> None:
    assert is_test_file("modules/foo/src/testIntegration/java/FooTest.java")
    assert is_test_file("modules/foo-test/src/main/java/Helper.java")
    assert is_test_file("modules/foo/src/main/java/FooTest.java")
    assert not is_test_file("modules/foo/src/main/java/Foo.java")
