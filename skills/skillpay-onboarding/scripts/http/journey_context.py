"""Onboarding journey policy over shared SkillPay correlation storage."""
from journey_common import JourneyStoreBase
from journey_common import attributes as common_attributes

CORRELATIONS = ('purchaseAttemptId', 'paymentAttemptId', 'installAttemptId', 'intentId', 'fulfillmentAttemptId')

class JourneyStore(JourneyStoreBase):
    pass


def attributes(context, **extra):
    return common_attributes(context, CORRELATIONS, **extra)
