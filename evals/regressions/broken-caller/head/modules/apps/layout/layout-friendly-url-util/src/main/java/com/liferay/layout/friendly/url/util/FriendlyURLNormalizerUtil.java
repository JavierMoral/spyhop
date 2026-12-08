package com.liferay.layout.friendly.url.util;

/**
 * @author Eval
 */
public class FriendlyURLNormalizerUtil {

	public static String normalize(String name) {
		if (name.isBlank()) {
			throw new IllegalArgumentException("The name is blank");
		}

		String friendlyURL = name.trim();

		friendlyURL = friendlyURL.toLowerCase();

		friendlyURL = friendlyURL.replaceAll("\\s*-\\s*", "-");

		return friendlyURL.replaceAll("\\s+", "-");
	}

}
