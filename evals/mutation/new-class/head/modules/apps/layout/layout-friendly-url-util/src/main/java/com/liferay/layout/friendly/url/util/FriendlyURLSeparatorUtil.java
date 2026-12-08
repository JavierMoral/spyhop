package com.liferay.layout.friendly.url.util;

/**
 * @author Eval
 */
public class FriendlyURLSeparatorUtil {

	public static String collapse(String friendlyURL) {
		friendlyURL = friendlyURL.replaceAll("\\s*-\\s*", "-");

		return friendlyURL.replaceAll("\\s+", "-");
	}

}
