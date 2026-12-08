package com.liferay.layout.friendly.url.util;

/**
 * @author Eval
 */
public class FriendlyURLNormalizerUtil {

	public static String normalize(String name) {
		String friendlyURL = name.trim();

		friendlyURL = friendlyURL.toLowerCase();

		return FriendlyURLSeparatorUtil.collapse(friendlyURL);
	}

}
