package com.liferay.layout.page.template.service.impl;

import com.liferay.layout.friendly.url.util.FriendlyURLNormalizerUtil;

import java.util.Locale;
import java.util.Map;

/**
 * @author Eval
 */
public class LayoutPageTemplateEntryLocalServiceImpl {

	public String getDefaultFriendlyURL(
		Map<Locale, String> nameMap, Locale locale) {

		String name = nameMap.getOrDefault(locale, "");

		return "/" + FriendlyURLNormalizerUtil.normalize(name);
	}

}
