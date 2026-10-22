# projects/admin.py

from django.contrib import admin
from .models import Project

@admin.register(Project)
class ProjectAdmin(admin.ModelAdmin):
    # CORRECT: Use the custom method 'display_scos'
    list_display = ('title', 'customer', 'location', 'status', 'display_scos')
    
    # CORRECT: We can't filter by a ManyToMany field directly in list_filter, so we remove it for now.
    list_filter = ('status',)
    
    # CORRECT: Search by the new field 'assigned_scos'
    search_fields = ('title', 'quotation__enquiry__customer__name', 'assigned_scos__username')
    
    readonly_fields = ('customer', 'location', 'created_at', 'updated_at')

    fieldsets = (
        ('Project Information', {
            'fields': ('title', 'status', 'quotation')
        }),
        ('Assignment', {
            # CORRECT: Use the new field 'assigned_scos'
            'fields': ('assigned_scos',)
        }),
        ('Derived Information', {
            'fields': ('customer', 'location')
        }),
        ('Timestamps', {
            'fields': ('created_at', 'updated_at')
        }),
    )

    # This custom method is used in 'list_display' to show the SCOs
    def display_scos(self, obj):
        return ", ".join([sco.username for sco in obj.assigned_scos.all()])
    
    display_scos.short_description = 'Assigned SCOs'



from .models import ProjectDeletionLog

@admin.register(ProjectDeletionLog)
class ProjectDeletionLogAdmin(admin.ModelAdmin):
    list_display = ('project_title', 'customer_name', 'deleted_by_username', 'deleted_at', 'total_invoiced', 'total_received')
    search_fields = ('project_title', 'customer_name', 'deleted_by_username', 'invoice_summary')
    readonly_fields = [f.name for f in ProjectDeletionLog._meta.fields]

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
