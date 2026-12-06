from datetime import datetime, timedelta
from flask_sqlalchemy import SQLAlchemy
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
import uuid

db = SQLAlchemy()

# Tabelas de associação (Many-to-Many)
workspace_members = db.Table('workspace_members',
    db.Column('user_id', db.Integer, db.ForeignKey('users.id'), primary_key=True),
    db.Column('workspace_id', db.Integer, db.ForeignKey('workspaces.id'), primary_key=True),
    db.Column('role', db.String(50), default='member'),  # owner, admin, member, viewer
    db.Column('joined_at', db.DateTime, default=datetime.utcnow)
)

project_members = db.Table('project_members',
    db.Column('user_id', db.Integer, db.ForeignKey('users.id'), primary_key=True),
    db.Column('project_id', db.Integer, db.ForeignKey('projects.id'), primary_key=True),
    db.Column('role', db.String(50), default='member')
)

task_assignees = db.Table('task_assignees',
    db.Column('user_id', db.Integer, db.ForeignKey('users.id'), primary_key=True),
    db.Column('task_id', db.Integer, db.ForeignKey('tasks.id'), primary_key=True),
    db.Column('assigned_at', db.DateTime, default=datetime.utcnow)
)

task_tags = db.Table('task_tags',
    db.Column('task_id', db.Integer, db.ForeignKey('tasks.id'), primary_key=True),
    db.Column('tag_id', db.Integer, db.ForeignKey('tags.id'), primary_key=True)
)


class User(UserMixin, db.Model):
    """Modelo de Usuário"""
    __tablename__ = 'users'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    full_name = db.Column(db.String(150))
    avatar = db.Column(db.String(255), default='default-avatar.png')
    bio = db.Column(db.Text)
    
    # Configurações
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)
    email_verified = db.Column(db.Boolean, default=False)
    
    # Assinatura
    subscription_plan = db.Column(db.String(50), default='free')  # free, pro, business
    subscription_status = db.Column(db.String(50), default='active')  # active, canceled, past_due
    stripe_customer_id = db.Column(db.String(255))
    stripe_subscription_id = db.Column(db.String(255))
    subscription_end_date = db.Column(db.DateTime)
    
    # Timestamps
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    last_login = db.Column(db.DateTime)
    
    # Relacionamentos
    owned_workspaces = db.relationship('Workspace', backref='owner', lazy=True, foreign_keys='Workspace.owner_id')
    workspaces = db.relationship('Workspace', secondary=workspace_members, backref='members')
    created_tasks = db.relationship('Task', backref='creator', lazy=True, foreign_keys='Task.creator_id')
    assigned_tasks = db.relationship('Task', secondary=task_assignees, backref='assignees')
    comments = db.relationship('Comment', backref='author', lazy=True)
    notifications = db.relationship('Notification', backref='user', lazy=True)
    
    def set_password(self, password):
        self.password_hash = generate_password_hash(password)
    
    def check_password(self, password):
        return check_password_hash(self.password_hash, password)
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'username': self.username,
            'email': self.email,
            'full_name': self.full_name,
            'avatar': self.avatar,
            'bio': self.bio,
            'is_admin': self.is_admin,
            'is_active': self.is_active,
            'subscription_plan': self.subscription_plan,
            'subscription_status': self.subscription_status,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'last_login': self.last_login.isoformat() if self.last_login else None
        }


class Workspace(db.Model):
    """Workspace - Nível mais alto de organização"""
    __tablename__ = 'workspaces'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(150), nullable=False)
    slug = db.Column(db.String(150), unique=True, index=True)
    description = db.Column(db.Text)
    icon = db.Column(db.String(50), default='🏢')
    color = db.Column(db.String(7), default='#1E64F0')
    
    owner_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relacionamentos
    spaces = db.relationship('Space', backref='workspace', lazy=True, cascade='all, delete-orphan')
    projects = db.relationship('Project', backref='workspace', lazy=True, cascade='all, delete-orphan')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'name': self.name,
            'slug': self.slug,
            'description': self.description,
            'icon': self.icon,
            'color': self.color,
            'owner_id': self.owner_id,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class WorkspaceInvite(db.Model):
    """Convites para participação em workspaces"""
    __tablename__ = 'workspace_invites'

    id = db.Column(db.Integer, primary_key=True)
    token = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    email = db.Column(db.String(120), nullable=False)
    status = db.Column(db.String(20), default='pending')  # pending, accepted, canceled
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    accepted_at = db.Column(db.DateTime)

    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'), nullable=False)
    invited_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    workspace = db.relationship('Workspace', backref='invites')
    inviter = db.relationship('User', backref='sent_invites')

    def to_dict(self):
        return {
            'id': self.id,
            'token': self.token,
            'email': self.email,
            'status': self.status,
            'workspace_id': self.workspace_id,
            'invited_by': self.invited_by,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'accepted_at': self.accepted_at.isoformat() if self.accepted_at else None
        }


class Space(db.Model):
    """Space - Agrupamento de projetos"""
    __tablename__ = 'spaces'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    icon = db.Column(db.String(50), default='📁')
    color = db.Column(db.String(7), default='#5AE4C3')
    
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'), nullable=False)
    
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relacionamentos
    projects = db.relationship('Project', backref='space', lazy=True, cascade='all, delete-orphan')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'name': self.name,
            'description': self.description,
            'icon': self.icon,
            'color': self.color,
            'workspace_id': self.workspace_id,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class Project(db.Model):
    """Projeto"""
    __tablename__ = 'projects'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    icon = db.Column(db.String(50), default='📋')
    color = db.Column(db.String(7), default='#1E64F0')
    
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'), nullable=False)
    space_id = db.Column(db.Integer, db.ForeignKey('spaces.id'))
    
    # Datas
    start_date = db.Column(db.DateTime)
    due_date = db.Column(db.DateTime)
    
    # Status
    status = db.Column(db.String(50), default='active')  # active, on_hold, completed, archived
    progress = db.Column(db.Integer, default=0)  # 0-100
    
    is_active = db.Column(db.Boolean, default=True)
    is_private = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relacionamentos
    lists = db.relationship('TaskList', backref='project', lazy=True, cascade='all, delete-orphan')
    tasks = db.relationship('Task', backref='project', lazy=True, cascade='all, delete-orphan')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'name': self.name,
            'description': self.description,
            'icon': self.icon,
            'color': self.color,
            'workspace_id': self.workspace_id,
            'space_id': self.space_id,
            'status': self.status,
            'progress': self.progress,
            'start_date': self.start_date.isoformat() if self.start_date else None,
            'due_date': self.due_date.isoformat() if self.due_date else None,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class TaskList(db.Model):
    """Lista de tarefas"""
    __tablename__ = 'task_lists'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    name = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text)
    color = db.Column(db.String(7), default='#5AE4C3')
    
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'), nullable=False)
    position = db.Column(db.Integer, default=0)
    
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relacionamentos
    tasks = db.relationship('Task', backref='task_list', lazy=True, cascade='all, delete-orphan')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'name': self.name,
            'description': self.description,
            'color': self.color,
            'project_id': self.project_id,
            'position': self.position,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class Task(db.Model):
    """Tarefa"""
    __tablename__ = 'tasks'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    
    # Relacionamentos
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'), nullable=False)
    list_id = db.Column(db.Integer, db.ForeignKey('task_lists.id'))
    parent_task_id = db.Column(db.Integer, db.ForeignKey('tasks.id'))  # Para subtarefas
    creator_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    # Status e prioridade
    status = db.Column(db.String(50), default='todo')  # todo, in_progress, review, done
    priority = db.Column(db.String(50), default='medium')  # low, medium, high, urgent
    
    # Datas
    start_date = db.Column(db.DateTime)
    due_date = db.Column(db.DateTime)
    completed_at = db.Column(db.DateTime)
    
    # Estimativas
    estimated_hours = db.Column(db.Float)
    actual_hours = db.Column(db.Float, default=0)
    
    # Posição para ordenação
    position = db.Column(db.Integer, default=0)
    
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    # Relacionamentos
    subtasks = db.relationship('Task', backref=db.backref('parent_task', remote_side=[id]), lazy=True)
    comments = db.relationship('Comment', backref='task', lazy=True, cascade='all, delete-orphan')
    attachments = db.relationship('Attachment', backref='task', lazy=True, cascade='all, delete-orphan')
    checklists = db.relationship('Checklist', backref='task', lazy=True, cascade='all, delete-orphan')
    time_entries = db.relationship('TimeEntry', backref='task', lazy=True, cascade='all, delete-orphan')
    
    def to_dict(self):
        return {
            'id': self.id,
            'uuid': self.uuid,
            'title': self.title,
            'description': self.description,
            'project_id': self.project_id,
            'list_id': self.list_id,
            'parent_task_id': self.parent_task_id,
            'creator_id': self.creator_id,
            'status': self.status,
            'priority': self.priority,
            'start_date': self.start_date.isoformat() if self.start_date else None,
            'due_date': self.due_date.isoformat() if self.due_date else None,
            'completed_at': self.completed_at.isoformat() if self.completed_at else None,
            'estimated_hours': self.estimated_hours,
            'actual_hours': self.actual_hours,
            'position': self.position,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'assignees': [a.to_dict() for a in self.assignees]
        }


class Tag(db.Model):
    """Tags para organização"""
    __tablename__ = 'tags'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(50), nullable=False)
    color = db.Column(db.String(7), default='#5AE4C3')
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'), nullable=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Comment(db.Model):
    """Comentários em tarefas"""
    __tablename__ = 'comments'
    
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    
    task_id = db.Column(db.Integer, db.ForeignKey('tasks.id'), nullable=False)
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    is_edited = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)
    
    def to_dict(self):
        return {
            'id': self.id,
            'content': self.content,
            'task_id': self.task_id,
            'author': self.author.to_dict() if self.author else None,
            'is_edited': self.is_edited,
            'created_at': self.created_at.isoformat() if self.created_at else None,
            'updated_at': self.updated_at.isoformat() if self.updated_at else None
        }


class Attachment(db.Model):
    """Anexos"""
    __tablename__ = 'attachments'
    
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(255), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    file_path = db.Column(db.String(500), nullable=False)
    file_size = db.Column(db.Integer)
    mime_type = db.Column(db.String(100))
    
    task_id = db.Column(db.Integer, db.ForeignKey('tasks.id'), nullable=False)
    uploaded_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Checklist(db.Model):
    """Checklist dentro de tarefas"""
    __tablename__ = 'checklists'
    
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    is_completed = db.Column(db.Boolean, default=False)
    position = db.Column(db.Integer, default=0)
    
    task_id = db.Column(db.Integer, db.ForeignKey('tasks.id'), nullable=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime)


class TimeEntry(db.Model):
    """Rastreamento de tempo"""
    __tablename__ = 'time_entries'
    
    id = db.Column(db.Integer, primary_key=True)
    description = db.Column(db.String(255))
    hours = db.Column(db.Float, nullable=False)
    date = db.Column(db.DateTime, default=datetime.utcnow)
    
    task_id = db.Column(db.Integer, db.ForeignKey('tasks.id'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class Document(db.Model):
    """Documentos colaborativos"""
    __tablename__ = 'documents'
    
    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(255), nullable=False)
    content = db.Column(db.Text)
    
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'), nullable=False)
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'))
    author_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)


class Message(db.Model):
    """Mensagens do chat"""
    __tablename__ = 'messages'
    
    id = db.Column(db.Integer, primary_key=True)
    content = db.Column(db.Text, nullable=False)
    
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'))
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'))
    receiver_id = db.Column(db.Integer, db.ForeignKey('users.id'))  # Para mensagens diretas
    
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    sender = db.relationship('User', foreign_keys=[sender_id])
    receiver = db.relationship('User', foreign_keys=[receiver_id])


class Notification(db.Model):
    """Notificações"""
    __tablename__ = 'notifications'
    
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(255), nullable=False)
    content = db.Column(db.Text)
    type = db.Column(db.String(50))  # task_assigned, comment, mention, deadline, etc
    link = db.Column(db.String(500))
    
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    is_read = db.Column(db.Boolean, default=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'content': self.content,
            'type': self.type,
            'link': self.link,
            'is_read': self.is_read,
            'created_at': self.created_at.isoformat() if self.created_at else None
        }


class SubscriptionPlan(db.Model):
    """Planos de assinatura administráveis"""
    __tablename__ = 'subscription_plans'

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    slug = db.Column(db.String(50), unique=True, nullable=False)
    description = db.Column(db.String(255))
    badge_text = db.Column(db.String(50))
    highlight = db.Column(db.Boolean, default=False)
    is_default = db.Column(db.Boolean, default=False)
    order = db.Column(db.Integer, default=0)

    price_monthly = db.Column(db.Float, default=0)
    price_yearly = db.Column(db.Float)
    currency = db.Column(db.String(10), default='BRL')
    stripe_price_monthly_id = db.Column(db.String(255))
    stripe_price_yearly_id = db.Column(db.String(255))

    features = db.Column(db.JSON, default=list)
    is_active = db.Column(db.Boolean, default=True)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'name': self.name,
            'slug': self.slug,
            'description': self.description,
            'badge_text': self.badge_text,
            'highlight': self.highlight,
            'is_default': self.is_default,
            'order': self.order,
            'price_monthly': self.price_monthly,
            'price_yearly': self.price_yearly,
            'currency': self.currency,
            'stripe_price_monthly_id': self.stripe_price_monthly_id,
            'stripe_price_yearly_id': self.stripe_price_yearly_id,
            'features': self.features or [],
            'is_active': self.is_active
        }


class SystemSetting(db.Model):
    """Configurações globais administráveis"""
    __tablename__ = 'system_settings'

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(100), unique=True, nullable=False)
    value = db.Column(db.Text)
    category = db.Column(db.String(50), default='general')
    description = db.Column(db.Text)
    is_secret = db.Column(db.Boolean, default=False)

    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    updated_at = db.Column(db.DateTime, default=datetime.utcnow, onupdate=datetime.utcnow)

    def to_dict(self, include_value=False):
        data = {
            'id': self.id,
            'key': self.key,
            'category': self.category,
            'description': self.description,
            'is_secret': self.is_secret,
            'has_value': bool(self.value)
        }
        if include_value or not self.is_secret:
            data['value'] = self.value
        return data


class Automation(db.Model):
    """Automações"""
    __tablename__ = 'automations'
    
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    
    trigger_type = db.Column(db.String(50))  # task_created, task_completed, status_changed, etc
    trigger_conditions = db.Column(db.Text)  # JSON
    actions = db.Column(db.Text)  # JSON
    
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'), nullable=False)
    project_id = db.Column(db.Integer, db.ForeignKey('projects.id'))
    
    is_active = db.Column(db.Boolean, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class ActivityLog(db.Model):
    """Log de atividades"""
    __tablename__ = 'activity_logs'
    
    id = db.Column(db.Integer, primary_key=True)
    action = db.Column(db.String(100), nullable=False)
    entity_type = db.Column(db.String(50))  # task, project, workspace, etc
    entity_id = db.Column(db.Integer)
    details = db.Column(db.Text)  # JSON
    
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    workspace_id = db.Column(db.Integer, db.ForeignKey('workspaces.id'))
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


# ==========================================
# RITUAL OS MODELS (New Architecture)
# ==========================================

class Goal(db.Model):
    """
    O 'Destino' ou 'Projeto'. 
    Representa o objetivo macro. Ex: 'Escrever um livro', 'Correr Maratona'.
    Substitui o conceito tradicional de Projeto em Project Management.
    """
    __tablename__ = 'goals'

    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(255), nullable=False)
    why = db.Column(db.Text)  # O 'Motivo' (Framework MPA)
    
    # Pilares da Vida
    pillar = db.Column(db.String(50), default='general') # mind, body, spirit, work, studies
    
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    status = db.Column(db.String(50), default='active')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Um Goal tem vários Systems (veículos) para ser atingido
    systems = db.relationship('System', backref='goal', lazy=True, cascade='all, delete-orphan')

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'why': self.why,
            'pillar': self.pillar,
            'status': self.status,
            'systems': [s.to_dict() for s in self.systems]
        }


class System(db.Model):
    """
    O 'Veículo'. 
    Conjunto de ações recorrentes. Não foca no fim, mas no processo.
    Ex: 'Rotina de Escrita Matinal', 'Treino de Base'.
    """
    __tablename__ = 'systems'

    id = db.Column(db.Integer, primary_key=True)
    uuid = db.Column(db.String(36), unique=True, default=lambda: str(uuid.uuid4()))
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text)
    
    goal_id = db.Column(db.Integer, db.ForeignKey('goals.id'), nullable=False)
    
    # Frequência (Ex: 'mon,wed,fri' ou 'daily')
    frequency = db.Column(db.String(100), default='daily')
    time_of_day = db.Column(db.String(50)) # morning, afternoon, evening
    
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Um System tem MicroActions (o que fazer exatamente)
    micro_actions = db.relationship('MicroAction', backref='system', lazy=True, cascade='all, delete-orphan')

    def get_current_streak(self):
        """Calcula dias consecutivos de completamento (The Chain)"""
        # Obter todos os logs onde alguma micro-ação deste sistema foi completada
        # Simplificação: Considera completado se houver CompletedAction linkada a uma MicroAction deste sistema
        
        # SQL puro para performance ou query complexa
        # 1. Pegar datas únicas onde houve completamento de ações deste sistema
        completed_dates = db.session.query(DailyLog.date)\
            .join(CompletedAction)\
            .join(MicroAction)\
            .filter(MicroAction.system_id == self.id)\
            .order_by(DailyLog.date.desc())\
            .distinct()\
            .all()
            
        if not completed_dates:
            return 0
            
        dates = [d[0] for d in completed_dates]
        
        # Verificar hoje ou ontem (para manter streak vivo)
        today = datetime.utcnow().date()
        yesterday = today - timedelta(days=1)
        
        if dates[0] != today and dates[0] != yesterday:
            return 0
            
        streak = 0
        current_check = dates[0]
        
        # Se a última foi hoje, começamos a checar de hoje. Se foi ontem, de ontem.
        # Loop para trás
        for i, date in enumerate(dates):
            expected = current_check - timedelta(days=i)
            # Na lógica real, precisamos verificar buracos.
            # Aqui vamos simplificar: se a data[i] for igual a (data_inicial - i dias), streak++
            
            # Ajuste: dates é lista de datas reais.
            # Se dates[0] é hoje (03/01), dates[1] deve ser ontem (02/01)
            
            # Vamos iterar verificando a continuidade
            # Mas cuidado: a lista 'dates' pode ter buracos.
            pass
        
        # Re-implementação robusta:
        streak = 1
        last_date = dates[0]
        
        for date in dates[1:]:
            delta = (last_date - date).days
            if delta == 1:
                streak += 1
                last_date = date
            else:
                break
                
        return streak

    def to_dict(self):
        return {
            'id': self.id,
            'title': self.title,
            'description': self.description,
            'frequency': self.frequency,
            'current_streak': self.get_current_streak(),
            'micro_actions': [m.to_dict() for m in self.micro_actions]
        }


class MicroAction(db.Model):
    """
    A Unidade Atômica.
    Contém a versão 'Ideal' e a versão 'Pior Dia' (Resiliência).
    """
    __tablename__ = 'micro_actions'

    id = db.Column(db.Integer, primary_key=True)
    system_id = db.Column(db.Integer, db.ForeignKey('systems.id'), nullable=False)
    
    # Ação no dia Ideal (Ex: 'Escrever 1000 palavras')
    action_ideal = db.Column(db.String(255), nullable=False)
    
    # Ação no Pior Dia (Ex: 'Escrever 1 frase') - Chave da filosofia
    action_bad_day = db.Column(db.String(255), nullable=False)
    
    duration_minutes = db.Column(db.Integer, default=15)
    
    def to_dict(self):
        return {
            'id': self.id,
            'action_ideal': self.action_ideal,
            'action_bad_day': self.action_bad_day,
            'duration_minutes': self.duration_minutes
        }


class DailyLog(db.Model):
    """
    Registro do Dia.
    Captura o 'Mood' do usuário e o que foi feito.
    """
    __tablename__ = 'daily_logs'

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    
    date = db.Column(db.Date, default=datetime.utcnow)
    
    # O estado do usuário naquele dia (determina qual versão da tarefa aparece)
    mood = db.Column(db.String(20), default='normal') # normal, hard
    
    notes = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    
    # Ações concluídas neste dia
    completed_actions = db.relationship('CompletedAction', backref='daily_log', lazy=True, cascade='all, delete-orphan')


class CompletedAction(db.Model):
    """ Rastreia qual MicroAction foi feita e em qual modo """
    __tablename__ = 'completed_actions'
    
    id = db.Column(db.Integer, primary_key=True)
    daily_log_id = db.Column(db.Integer, db.ForeignKey('daily_logs.id'), nullable=False)
    micro_action_id = db.Column(db.Integer, db.ForeignKey('micro_actions.id'), nullable=False)
    
    # Se fez a versão ideal ou a versão 'bad day'
    version_completed = db.Column(db.String(20)) # ideal, bad_day
    
    completed_at = db.Column(db.DateTime, default=datetime.utcnow)


# ==========================================
# RITUALOS FITNESS / WEARABLE DATA
# ==========================================

class FitnessOAuthConnection(db.Model):
    """Per-user OAuth credentials; tokens are encrypted by the application before storage."""
    __tablename__ = 'fitness_oauth_connections'
    __table_args__ = (db.UniqueConstraint('user_id', 'provider', name='uq_fitness_oauth_user_provider'),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    provider = db.Column(db.String(40), nullable=False, index=True)
    access_token_encrypted = db.Column(db.Text, nullable=False)
    refresh_token_encrypted = db.Column(db.Text, nullable=False)
    granted_scopes = db.Column(db.String(255), nullable=False, default='')
    expires_at = db.Column(db.DateTime)
    connected_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
    last_sync_at = db.Column(db.DateTime)


class FitnessDevice(db.Model):
    """Paired companion device. Provider OAuth credentials are never stored here."""
    __tablename__ = 'fitness_devices'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    device_id = db.Column(db.String(120), nullable=False, unique=True, index=True)
    device_name = db.Column(db.String(120), nullable=False, default='Wearable')
    platform = db.Column(db.String(40), nullable=False, default='generic')
    token_hash = db.Column(db.String(64), nullable=False, unique=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)
    last_sync_at = db.Column(db.DateTime)


class FitnessPairingCode(db.Model):
    """Short-lived one-use code to pair a companion wearable client."""
    __tablename__ = 'fitness_pairing_codes'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    code = db.Column(db.String(8), nullable=False, unique=True, index=True)
    expires_at = db.Column(db.DateTime, nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class FitnessActivity(db.Model):
    """Normalized activity and wellness sample. Values are user-owned and source-labelled."""
    __tablename__ = 'fitness_activities'
    __table_args__ = (db.UniqueConstraint('user_id', 'source', 'external_id', name='uq_fitness_activity_source_ref'),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    activity_date = db.Column(db.Date, nullable=False, index=True)
    source = db.Column(db.String(40), nullable=False, default='manual')
    external_id = db.Column(db.String(96), nullable=False)
    device_name = db.Column(db.String(120))
    activity_type = db.Column(db.String(40), nullable=False, default='wellness')
    duration_minutes = db.Column(db.Float)
    distance_km = db.Column(db.Float)
    avg_hr = db.Column(db.Integer)
    max_hr = db.Column(db.Integer)
    resting_hr = db.Column(db.Integer)
    baseline_resting_hr = db.Column(db.Integer)
    hrv_ms = db.Column(db.Float)
    baseline_hrv_ms = db.Column(db.Float)
    sleep_hours = db.Column(db.Float)
    steps = db.Column(db.Integer)
    calories = db.Column(db.Float)
    training_load = db.Column(db.Float)
    recovery_score = db.Column(db.Integer)
    stress_score = db.Column(db.Integer)
    vo2max = db.Column(db.Float)
    rpe = db.Column(db.Integer)
    raw_data = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def to_dict(self):
        return {
            'id': self.id,
            'date': self.activity_date.isoformat() if self.activity_date else None,
            'source': self.source,
            'device_name': self.device_name,
            'activity_type': self.activity_type,
            'duration_minutes': self.duration_minutes,
            'distance_km': self.distance_km,
            'avg_hr': self.avg_hr,
            'max_hr': self.max_hr,
            'resting_hr': self.resting_hr,
            'baseline_resting_hr': self.baseline_resting_hr,
            'hrv_ms': self.hrv_ms,
            'baseline_hrv_ms': self.baseline_hrv_ms,
            'sleep_hours': self.sleep_hours,
            'steps': self.steps,
            'calories': self.calories,
            'training_load': self.training_load,
            'recovery_score': self.recovery_score,
            'stress_score': self.stress_score,
            'vo2max': self.vo2max,
            'rpe': self.rpe,
            'created_at': self.created_at.isoformat() if self.created_at else None,
        }


class FitnessTrainingPlan(db.Model):
    """Versioned user-specific locally generated training plan."""
    __tablename__ = 'fitness_training_plans'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    week_start = db.Column(db.Date, nullable=False, index=True)
    plan_data = db.Column(db.Text, nullable=False)
    generation_mode = db.Column(db.String(40), nullable=False, default='deterministic_fallback')
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class FitnessPlanFeedback(db.Model):
    """Minimal user-owned post-session feedback; no free-form health notes."""
    __tablename__ = 'fitness_plan_feedback'
    __table_args__ = (db.UniqueConstraint('user_id', 'plan_id', 'session_date', name='uq_fitness_feedback_user_plan_day'),)
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    plan_id = db.Column(db.Integer, db.ForeignKey('fitness_training_plans.id'), nullable=False, index=True)
    session_date = db.Column(db.Date, nullable=False, index=True)
    response = db.Column(db.String(32), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow, nullable=False)
