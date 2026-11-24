"""Resources API (plan §4 Phase 3): rooms CRUD + availability rules."""

from __future__ import annotations

from django.shortcuts import get_object_or_404
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from accounts.policy import MethodActionPermission, get_org
from audit.models import Action
from audit.services import audit

from .models import AvailabilityRule, Resource
from .serializers import AvailabilityRuleSerializer, ResourceSerializer

RESOURCE_ACTIONS = ("resources.view", "resources.manage")


class ResourceListCreateView(APIView):
    required_actions = {"GET": ("resources.view",), "POST": ("resources.manage",)}
    permission_classes = [MethodActionPermission]

    def get(self, request):
        queryset = Resource.objects.filter(org=get_org(request.user)).order_by("name")
        resource_type = (request.query_params.get("type") or "").strip().upper()
        if resource_type:
            queryset = queryset.filter(type=resource_type)
        return Response(ResourceSerializer(queryset, many=True).data)

    def post(self, request):
        serializer = ResourceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        resource = serializer.save(org=get_org(request.user))
        audit(
            Action.ROOM_ASSIGNED,  # coarse but distinct; resources are ops objects
            request=request,
            actor=request.user,
            org=resource.org,
            entity_type="resource",
            entity_id=resource.pk,
        )
        return Response(ResourceSerializer(resource).data, status=status.HTTP_201_CREATED)


class ResourceDetailView(APIView):
    required_actions = {
        "GET": ("resources.view",),
        "PATCH": ("resources.manage",),
    }
    permission_classes = [MethodActionPermission]

    def get(self, request, pk):
        resource = get_object_or_404(Resource, pk=pk, org=get_org(request.user))
        return Response(ResourceSerializer(resource).data)

    def patch(self, request, pk):
        resource = get_object_or_404(Resource, pk=pk, org=get_org(request.user))
        serializer = ResourceSerializer(resource, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        resource = serializer.save()
        return Response(ResourceSerializer(resource).data)


class RuleListCreateView(APIView):
    required_actions = {
        "GET": ("resources.view",),
        "POST": ("resources.manage",),
    }
    permission_classes = [MethodActionPermission]

    def _resource(self, request, resource_pk):
        return get_object_or_404(Resource, pk=resource_pk, org=get_org(request.user))

    def get(self, request, resource_pk):
        rules = self._resource(request, resource_pk).availability_rules.all()
        return Response(AvailabilityRuleSerializer(rules, many=True).data)

    def post(self, request, resource_pk):
        resource = self._resource(request, resource_pk)
        serializer = AvailabilityRuleSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        rule = serializer.save(resource=resource)
        audit(
            Action.ROOM_ASSIGNED,
            request=request,
            actor=request.user,
            org=resource.org,
            entity_type="availability_rule",
            entity_id=rule.pk,
        )
        return Response(AvailabilityRuleSerializer(rule).data, status=status.HTTP_201_CREATED)


class RuleDeleteView(APIView):
    required_actions = {"DELETE": ("resources.manage",)}
    permission_classes = [MethodActionPermission]

    def delete(self, request, resource_pk, pk):
        resource = get_object_or_404(Resource, pk=resource_pk, org=get_org(request.user))
        rule = get_object_or_404(AvailabilityRule, pk=pk, resource=resource)
        rule.delete()
        return Response(status=status.HTTP_204_NO_CONTENT)
