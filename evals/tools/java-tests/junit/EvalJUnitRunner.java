import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;

import org.junit.Before;
import org.junit.Ignore;
import org.junit.Test;

/**
 * Runs the JUnit 4 tests "class" or "class.method" of the arguments and
 * prints the result as Gradle prints it.
 */
public class EvalJUnitRunner {

	public static void main(String[] arguments) throws Exception {
		int completed = 0;
		int failed = 0;
		int skipped = 0;

		for (String argument : arguments) {
			int index = argument.indexOf('#');

			Class<?> clazz = Class.forName(
				(index < 0) ? argument : argument.substring(0, index));

			String only = (index < 0) ? null : argument.substring(index + 1);

			List<Method> befores = new ArrayList<>();
			List<Method> tests = new ArrayList<>();

			for (Method method : clazz.getMethods()) {
				if (method.isAnnotationPresent(Before.class)) {
					befores.add(method);
				}

				if (method.isAnnotationPresent(Test.class) &&
					((only == null) || only.equals(method.getName()))) {

					tests.add(method);
				}
			}

			tests.sort(Comparator.comparing(Method::getName));

			for (Method test : tests) {
				if (test.isAnnotationPresent(Ignore.class) ||
					clazz.isAnnotationPresent(Ignore.class)) {

					skipped++;

					System.out.println(
						clazz.getName() + " > " + test.getName() + " SKIPPED");

					continue;
				}

				completed++;

				try {
					Object instance =
						Modifier.isStatic(test.getModifiers()) ? null :
							clazz.getDeclaredConstructor().newInstance();

					for (Method before : befores) {
						before.invoke(instance);
					}

					test.invoke(instance);

					System.out.println(
						clazz.getName() + " > " + test.getName() + " PASSED");
				}
				catch (InvocationTargetException invocationTargetException) {
					failed++;

					Throwable cause = invocationTargetException.getCause();

					System.out.println(
						"\n" + clazz.getName() + " > " + test.getName() +
							" FAILED");
					System.out.println("    " + cause);

					for (StackTraceElement element : cause.getStackTrace()) {
						if (element.getClassName().equals(clazz.getName())) {
							System.out.println("        at " + element);
						}
					}
				}
			}
		}

		System.out.println();

		String summary = completed + " tests completed, " + failed + " failed";

		if (skipped > 0) {
			summary += ", " + skipped + " skipped";
		}

		System.out.println(summary);

		System.exit((failed > 0) ? 1 : 0);
	}

}
