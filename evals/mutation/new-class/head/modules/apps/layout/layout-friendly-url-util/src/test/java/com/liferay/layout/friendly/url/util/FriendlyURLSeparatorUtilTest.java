package com.liferay.layout.friendly.url.util;

import org.junit.Assert;
import org.junit.Test;

/**
 * @author Eval
 */
public class FriendlyURLSeparatorUtilTest {

	@Test
	public void testCollapseDashBetweenSpaces() {
		Assert.assertEquals(
			"my-page", FriendlyURLSeparatorUtil.collapse("my - page"));
	}

}
