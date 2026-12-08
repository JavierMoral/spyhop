package com.liferay.layout.friendly.url.util;

import org.junit.Assert;
import org.junit.Test;

/**
 * @author Eval
 */
public class FriendlyURLNormalizerUtilTest {

	@Test
	public void testNormalizeKeepsConsecutiveDashes() {
		Assert.assertEquals(
			"a--b", FriendlyURLNormalizerUtil.normalize("a--b"));
	}

	@Test
	public void testNormalizeLowerCase() {
		Assert.assertEquals(
			"my-page", FriendlyURLNormalizerUtil.normalize("My Page"));
	}

	@Test
	public void testNormalizeTrims() {
		Assert.assertEquals(
			"page", FriendlyURLNormalizerUtil.normalize("  Page "));
	}

	@Test
	public void testNormalizeRemovesAccents() {
		Assert.assertEquals(
			"cafe", FriendlyURLNormalizerUtil.normalize("Café"));
	}

	@Test
	public void testNormalizeWithDashBetweenSpaces() {
		Assert.assertEquals(
			"my-page", FriendlyURLNormalizerUtil.normalize("My - Page"));
	}

}
