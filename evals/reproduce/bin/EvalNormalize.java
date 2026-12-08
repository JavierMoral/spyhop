/**
 * Prints the friendly URL that the deployed FriendlyURLNormalizerUtil gives
 * for the name of the argument.
 */
public class EvalNormalize {

	public static void main(String[] arguments) throws Exception {
		Class<?> clazz = Class.forName(
			"com.liferay.layout.friendly.url.util.FriendlyURLNormalizerUtil");

		System.out.println(
			clazz.getMethod(
				"normalize", String.class
			).invoke(
				null, arguments[0]
			));
	}

}
